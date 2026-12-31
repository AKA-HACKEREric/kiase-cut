"""When the values being changed (liveedit.Holds) start and end, and motion recording: while playing, a value that
has keyframes gets them as playback goes, from its first change until the interaction ends.

Every source of a live change goes through here:
  change(items, source)  a value still being changed (a drag's tick, a number queued by a panel)
  commit(items, source)  a source wants to make its edit; True when a recording takes it instead
  release / cancel       the edit is made by the caller, or given up

A recording ends when the mouse is let go after a drag, after PAUSE_S without a change (the wheel, typing), and at
once when playback stops, jumps or goes round its loop, or another edit is made. It is one undo step."""
import time

from PySide6.QtCore import QObject, QTimer

from .. import curves, edit, liveedit, project, rack

PAUSE_S = 1.5                      # this long without a change: let go (the wheel and typing have no release; a slow
#                                    wheel's notches stay one recording - at 0.5 each one ran back to the old curve)
POLL_MS = 30
DONE_S = 1.0                       # how long a source's late commit of what was just recorded is known as that


class LiveSync(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.holds = liveedit.Holds()
        self.recording = False
        self.blocked = False          # a recording was cut while its interaction goes on: the rest of it is not recorded
        self.dragged = False          # the mouse was down for a change of this recording
        self.session = set()          # the names the recording will write
        self.tracks = {}              # name -> [[time, value]] taken as playback went (the keyframed ones)
        self.path = []                # the level the recording is on
        self.last_change = 0.0
        self.last_pos = 0
        self.done = {}                # what the last recording wrote (name -> value), for DONE_S
        self.done_at = 0.0
        self.timer = QTimer(self, interval=POLL_MS)
        self.timer.timeout.connect(self.poll)

    # -- lookups --------------------------------------------------------------------------------
    def _time(self, name):
        """Where on its own clock the value is now (a clip's time, or the timeline's), or None outside the clip."""
        cid = name[0]
        if cid == liveedit.RACK:
            return self.win.playhead_us()
        try:
            dur = edit.find(self.win.container(), cid)[1]["duration_us"]
            t = self.win.clip_time(cid)
        except (edit.EditError, KeyError):
            return None
        return t if 0 <= t <= dur else None

    def _param(self, name):
        """The value as the project has it."""
        cid, group, key = name
        if cid == liveedit.RACK:
            p = rack.find(self.win.proj, group)
            return p.get("value") if p is not None else None
        try:
            return edit.holder(edit.find(self.win.container(), cid)[1], group).get(key)
        except (edit.EditError, KeyError, TypeError, AttributeError):
            return None

    def now(self, name):
        """The value as the project has it, at the playhead (a number; None: there is none)."""
        v = curves.value(self._param(name), self._time(name) or 0)
        return v if isinstance(v, (int, float)) else None

    def _recordable(self, name):
        return curves.is_animated(self._param(name)) and self._time(name) is not None

    # -- from the sources -----------------------------------------------------------------------
    def change(self, items, source):
        """items: [(clip id, group, key, value)], as they will be stored. True when a recording has them."""
        names = [i[:3] for i in items]
        held = self.win.held_down()
        if self.recording and not held and not self.dragged and not self.session & set(names):
            self.finish()                      # (another value, no drag going on: the one before is done with)
        differs = False
        for cid, group, key, value in items:
            was = self.holds.get((cid, group, key))
            differs = differs or was is None or was.value != value
        level = self.win.container()
        self.holds.canvas = (level.get("width") or self.win.proj["width"], level.get("height") or self.win.proj["height"])
        for cid, group, key, value in items:
            self.holds.set((cid, group, key), value, source)
        if differs:
            for n in names:
                self.done.pop(n, None)
            self.last_change = time.monotonic()
        if self.blocked:
            self.timer.start()
            return False
        if not self.recording:
            if not (self.win.playing and any(self._recordable(n) for n in names)):
                return False
            self.recording, self.dragged = True, False
            self.session, self.tracks = set(), {}
            self.path, self.last_pos = list(self.win.path_ids), self.win.pos
            self.last_change = time.monotonic()
        self.session.update(names)
        for n in names:
            if n not in self.tracks and self._recordable(n):
                self.tracks[n] = []
        self.dragged = self.dragged or held
        self.sample(names)
        self.timer.start()
        return True

    def commit(self, items, source):
        """A source's edit of `items`. True: nothing for the caller to do, the recording has it (or just wrote it)."""
        names = [i[:3] for i in items]
        if self.done and time.monotonic() - self.done_at < DONE_S and \
                all(i[:3] in self.done and self.done[i[:3]] == i[3] for i in items):
            self.holds.release(names)          # (a picker's OK, a late write of what the recording ended on)
            return True
        if self.recording and self.session & set(names):
            return self.change(items, source)
        if self.win.playing and not self.blocked and any(self._recordable(n) for n in names):
            return self.change(items, source)
        return False

    def hold_whole(self, items, source):
        """Whole parameters being changed (the curve editor's keys): shown, never recorded."""
        self.finish()
        for cid, group, key, value in items:
            self.holds.set((cid, group, key), value, source, whole=True)

    def release(self, names):
        self.holds.release(names)

    def cancel(self, source, but=()):
        """A source gave its change up: its values are the project's again, and nothing of them is recorded. but: the ids of
        clips whose values it goes on with."""
        self._gone(set(self.holds.release_source(source, but)))

    def only(self, items, source):
        """source's drag changes items and nothing else now: what it changed before - another key was held then - is the project's
        again (a corner dragged moves the clip too, with Alt it does not). Returns the names of those."""
        names = {i[:3] for i in items}
        gone = self.holds.release([n for n, h in self.holds.values.items() if h.source == source and n not in names])
        self._gone(set(gone))
        return gone

    def _gone(self, gone):
        """The values named gone are let go without an edit: nothing of them is recorded."""
        if gone & self.session:
            self.session -= gone
            for n in gone:
                self.tracks.pop(n, None)
            if not self.session:
                self.recording = self.dragged = False

    def clear(self):
        """Another project: nothing held belongs to it."""
        self.holds.clear()
        self.recording = self.blocked = self.dragged = False
        self.session, self.tracks, self.done = set(), {}, {}
        self.timer.stop()

    # -- the recording --------------------------------------------------------------------------
    def sample(self, names=None):
        for name in (self.tracks if names is None else [n for n in names if n in self.tracks]):
            h, t = self.holds.get(name), self._time(name)
            if h is None or t is None:
                continue
            track = self.tracks[name]
            if track and t - track[-1][0] <= edit.KEY_TOL_US:        # the same frame (or back a little): the newest value
                track[-1][1] = h.value
            else:
                track.append([t, h.value])

    def frame(self, pos):
        """Playback shows frame pos."""
        if not self.recording:
            return
        if pos < self.last_pos or self.win.path_ids != self.path:      # round the loop, a jump back, another level
            self.cut()
            return
        self.last_pos = pos
        self.sample()

    def poll(self):
        idle = not self.win.held_down() and time.monotonic() - self.last_change >= PAUSE_S
        if self.recording and (self.dragged and not self.win.held_down() or idle):
            self.finish()
        if self.blocked and idle:
            self.blocked = False
        if not self.recording and not self.blocked:
            self.timer.stop()

    def cut(self):
        """Playback stopped or jumped: what was recorded is written now. Changes that still belong to this
        interaction are plain ones."""
        if not self.recording:
            return
        going = self.win.held_down() or time.monotonic() - self.last_change < PAUSE_S
        self.finish()
        if going:
            self.blocked = True
            self.last_change = time.monotonic()
            self.timer.start()

    def finish(self):
        """Write the recording as one undo step. (What a panel still holds back of it comes later as a commit of the
        same values: commit knows it by `done`.)"""
        if not self.recording:
            return
        got = {n: (self.holds.get(n), self.tracks.get(n)) for n in self.session if self.holds.get(n) is not None}
        self.recording = self.dragged = False
        self.session, self.tracks = set(), {}
        if not got:
            return
        self.holds.release(list(got))
        self.done = {n: h.value for n, (h, _t) in got.items()}
        self.done_at = time.monotonic()
        self.win.write_recording(self.path, got)

    def write(self, root, level, got, key_times, now_us):
        """The recording `got` {name: (Held, [[time, value]] or None)} into the project (`level`: the one it was
        made on). key_times: where a keyframed value that was never inside its clip gets its key."""
        step = max(edit.US / max(self.win.fps, 1.0), edit.KEY_TOL_US + 1)
        here = {c["id"] for t in project.all_tracks(level["tracks"]) for c in t["clips"]}
        for (cid, group, key), (h, track) in sorted(got.items(), key=lambda kv: kv[1][1] is not None):    # (plain first)
            if cid == liveedit.RACK:
                if rack.find(root, group) is None:
                    continue
                if track:
                    edit.record_rack_value(root, group, track, step)
                else:
                    edit.set_rack_value(root, group, h.value, now_us)
            elif cid in here:
                if track:
                    edit.record_param(level, cid, group, key, track, step)
                else:
                    edit.write_held(level, cid, group, key, h.value, key_times.get(cid, 0))
