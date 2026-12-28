"""動態追蹤 in the main window: between the 追蹤 panel (track_panel.py), the points on the preview (trackgizmo.py) and
tracking.py.

While the panel is seen and the selected clip is a video, the preview shows its points at the playhead's frame. Tracking runs
on a thread of its own (Task); every frame found moves the points on the preview, and the playhead follows (at most every
FOLLOW_MS); when it ends - at the clip's end, a lost point, 停止 - what was found goes into the clip as one undo step (動態追蹤).
It goes on when another timeline is opened - whose playhead and preview it leaves alone - and what it found goes into its clip all the same
(backtoclip.py); with the project it ends, and nothing of it comes after that (stop_behind).
Dragging a point, changing the number of points or the box sizes, 清除追蹤 and 套用 are undo steps too.
"""
import copy
import time

from PySide6.QtCore import QObject, QThread, Signal

from .. import edit, project, tracking
from ..i18n import N_, tr
from . import backtoclip, closedwindows

US = 1_000_000
FOLLOW_MS = 100
WHY = {"lost": N_("跟丟了：把追蹤點拖到正確的位置再繼續追"), "no_frame": N_("讀不到下一格"), "cancelled": N_("停止了"), "end": ""}


class Task(QThread):
    found = Signal(object, int, list)          # itself, clip time, [[u, v, score]]
    done = Signal(object, list, str, str)      # itself, samples, why it stopped, an error ("" none)

    def __init__(self, clip, data, t0, t1, fps):
        super().__init__()
        self.args = (clip, data, t0, t1, fps)
        self.stop = False
        self.frames = None                     # (what reads the file)

    def halt(self):
        """Told to stop from the window's thread: also when it waits for an ffmpeg that does not answer."""
        self.stop = True
        if self.frames is not None:
            self.frames.abort()

    def _reading(self, frames):
        self.frames = frames
        if self.stop:                          # (told just before)
            frames.abort()

    def run(self):
        clip, data, t0, t1, fps = self.args
        try:
            samples, why = tracking.track(clip, data, t0, t1, fps, progress=lambda t, p: self.found.emit(self, int(t), p),
                                          cancelled=lambda: self.stop, reading=self._reading)
        except tracking.TrackError as exc:
            self.done.emit(self, [], "error", str(exc))
            return
        except Exception as exc:                   # (ffmpeg missing, a file that went away...: said, not a crash)
            self.done.emit(self, [], "error", repr(exc))
            return
        self.done.emit(self, samples, why, "")


class TrackControl(QObject):
    def __init__(self, win, panel, preview):
        super().__init__(win)
        self.win, self.panel, self.preview = win, panel, preview
        self.task = None
        self.live = None                       # while tracking: {"clip" (as it was then), "level" (its key), "data" (a copy, samples added as they come), ...}
        self.followed = 0.0
        closedwindows.also(self)
        panel.countChanged.connect(self.set_count)
        panel.sizesChanged.connect(self.set_sizes)
        panel.trackRequested.connect(self.start)
        panel.stopRequested.connect(self.stop)
        panel.clearRequested.connect(self.clear)
        panel.applyRequested.connect(self.apply)
        panel.rackRequested.connect(self.make_rack)
        preview.trackPointsMoved.connect(self.points_moved)

    # -- what is shown ------------------------------------------------------------------------------
    def seen(self):
        dock = self.win.panels.docks.get("track") if getattr(self.win, "panels", None) else None
        return dock is not None and dock.isVisible()

    def clip(self):
        """The selected video clip of the open level, or None."""
        sel = self.win.timeline.selected if self.win.proj else None
        return sel if sel is not None and sel.get("type") == "video" and (sel.get("media") or {}).get("path") else None

    def half_frame(self):
        return round(US / self.win.fps / 2)

    def frame_time(self, c):
        """The playhead in c's time, on the frame grid."""
        step = US / self.win.fps
        return round(round(self.win.clip_time(c["id"]) / step) * step)

    def refresh(self):
        """The selection, an edit or the playhead changed."""
        if not self.seen():
            self.preview.set_track_view(None)
            return
        if self.live is not None:
            if not self.here():
                self.preview.set_track_view(None)
            return
        c = self.clip()
        if c is None:
            self.panel.show_track(None, tr("選取一個影片片段"))
            self.preview.set_track_view(None)
            return
        data = c.get("track") or tracking.new_track(1)
        t = self.win.clip_time(c["id"])
        away = None if 0 <= t < c["duration_us"] else tr("播放頭不在這個片段上：移到片段上才看得到追蹤點")
        self.panel.show_track(data, away, targets=self.targets(c), samples=len(data.get("samples") or []))
        self.show_points(c["id"], data, self.frame_time(c))

    def show_points(self, cid, data, t):
        self.preview.set_track_view({"clip_id": cid, "points": tracking.points_at(data, t, self.half_frame()), "n": int(data["n"]),
                                     "size": data["size"], "search": data["search"], "busy": self.live is not None})

    def targets(self, c):
        """[(clip id, name)]: the visual clips of the level whose time meets c's (others first, c itself last: its own mask)."""
        level = self.win.container()
        starts = edit.abs_starts(level)
        s0 = starts.get(c["id"], 0)
        s1 = s0 + c["duration_us"]
        out, me = [], []
        for k in project.walk_clips(level["tracks"]):
            if k["type"] not in edit.VISUAL or k["type"] == "filter" or k["id"] not in starts:
                continue
            a = starts[k["id"]]
            if a < s1 and a + k["duration_us"] > s0:
                name = k.get("name") or k["type"]
                if k["id"] == c["id"]:
                    me.append((k["id"], tr("{name}（這個片段）").format(name=name)))
                else:
                    out.append((k["id"], name))
        return out + me

    # -- edits --------------------------------------------------------------------------------------
    def _data(self, c):
        return copy.deepcopy(c.get("track") or tracking.new_track(1))

    def set_count(self, n):
        c = self.clip()
        if c is not None:
            self.win.apply("追蹤點數", tracking.set_track, c["id"], tracking.new_track(n, c.get("track")))

    def set_sizes(self, vals):
        c = self.clip()
        if c is not None:
            data = self._data(c)
            data.update(vals)
            data["search"] = max(data["search"], data["size"] * 1.2)
            self.win.apply("追蹤框大小", tracking.set_track, c["id"], data)

    def points_moved(self, pts):
        c = self.clip()
        if c is not None and self.live is None:
            data = self._data(c)
            tracking.put_points(data, self.frame_time(c), pts, self.half_frame())
            self.win.apply("移動追蹤點", tracking.set_track, c["id"], data)

    def clear(self):
        c = self.clip()
        if c is not None and c.get("track"):
            data = self._data(c)
            data["samples"] = []
            self.win.apply("清除追蹤", tracking.set_track, c["id"], data)

    def apply(self, target_id, what):
        c = self.clip()
        if c is None:
            return
        view = self.win.view()
        self.win.apply("套用追蹤", tracking.apply, c["id"], target_id, what, self.frame_time(c), view["width"], view["height"])

    def make_rack(self):
        c = self.clip()
        if c is None:
            return
        names = self.win.apply_root("追蹤建立全局參數", tracking.make_rack_params, c["id"])
        if names:
            self.win.panels.show("rack")
            self.win.statusBar().showMessage(tr("全局參數架多了：{names}").format(names="、".join(names)), 8000)

    # -- tracking -----------------------------------------------------------------------------------
    def start(self, direction, one):
        c = self.clip()
        if c is None or self.task is not None or self.win.page_rules.refuse():
            return
        t0 = self.frame_time(c)
        step = US / self.win.fps
        t1 = (t0 + direction * step) if one else (c["duration_us"] if direction > 0 else 0)
        t1 = min(max(t1, 0), c["duration_us"])
        if abs(t1 - t0) < step / 2:
            return
        data = self._data(c)
        clip = copy.deepcopy(c)
        self.live = {"clip": clip, "level": self.win.level_key(), "data": data, "start": edit.abs_start(self.win.container(), c["id"]), "last": None}
        self.task = Task(clip, data, t0, t1, self.win.fps)
        self.task.found.connect(self._found)
        self.task.done.connect(self._done)
        self.panel.set_busy(True, tr("追蹤中…"))
        self.show_points(c["id"], data, t0)
        self.task.start()

    def stop(self):
        if self.task is not None:
            self.task.halt()

    def here(self):
        """Whether the clip that is being tracked is on the level that is open."""
        return self.win.proj is not None and self.live["level"] == self.win.level_key()

    def _found(self, task, t, pts):
        if task is not self.task:              # (of the project before)
            return
        lv = self.live
        tracking.merge_samples(lv["data"], [(t, pts)])
        lv["last"] = t
        n = len(lv["data"]["samples"])
        self.panel.status.setText(tr("追蹤中… {n} 格").format(n=n))
        if not self.here():
            return
        now = time.monotonic()
        if now - self.followed >= FOLLOW_MS / 1000:
            self.followed = now
            self._follow(lv["start"], t)
        self.preview.set_track_view(dict(self.preview.track_view or {}, clip_id=lv["clip"]["id"],
                                         points=[[p[0], p[1]] for p in pts], busy=True,
                                         n=int(lv["data"]["n"]), size=lv["data"]["size"], search=lv["data"]["search"]))

    def _follow(self, start, t):
        self.win.seek(round((start + t) / US * self.win.fps))

    def _done(self, task, samples, why, error):
        if task is not self.task:
            return
        here, lv = self.here(), self.live
        self.live = self.task = None
        task.wait()
        task.deleteLater()
        self.panel.set_busy(False, error or tr(WHY.get(why, "")))
        if samples:
            self._put(lv, samples, here)
        self.refresh()
        if error or why in ("lost", "no_frame"):
            self.panel.status.setText(error or tr(WHY[why]))

    def _put(self, lv, samples, here):
        win, data = self.win, lv["data"]
        tracking.merge_samples(data, samples)
        if here and lv["last"] is not None:
            self._follow(lv["start"], lv["last"])
        done, why = backtoclip.put(win, lv["level"], lv["clip"], "動態追蹤", lambda level: tracking.set_track(level, lv["clip"]["id"], data),
                                   tr("追蹤好了，但原本的片段已經不在，沒有放進去"),
                                   tr("追蹤好了，但片段在這期間改過（剪了開頭、變長、變速或換了素材），沒有放進去：請再追一次"))
        if why:
            win.statusBar().showMessage(why, 10000)
        elif done and not here:
            win.statusBar().showMessage(tr("追蹤好了，放在「{name}」裡的片段上").format(name=backtoclip.where(win, lv["level"])), 10000)

    def stop_behind(self):
        """See closedwindows.stop."""
        task, self.task, self.live = self.task, None, None
        if task is None:
            return None
        task.halt()
        self.panel.set_busy(False, "")
        self.preview.set_track_view(None)
        return tr("動態追蹤"), task.isRunning
