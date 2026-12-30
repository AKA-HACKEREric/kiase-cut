"""Preview playback on a worker thread, drawn by the live renderer (render.py).

The preview never builds MLT documents: it renders frames straight from a snapshot of
the project, so an edit or a drag shows on the next frame. Exports still go through MLT.
Scrubbing coalesces requests (only the newest position is drawn). While playing, audio
from the mixer goes to a QAudioSink, queued a little ahead of the pictures, and the clock the
pictures follow is put back to the sound whenever the sound falls behind it, so audio is the clock.
Video pictures come from ffmpeg streams while playing (videoreader.py, on the GPU for
heavy codecs) and from the engine for a single jump.

The sound output is made anew each time playing starts, on the system's default output at
that moment, and again while playing when the outputs change (headphones out or back in), so
the sound follows the device without restarting the program.

Positions are frames of view["fps"], the editor's own rate (時間線精度, which can be finer
than the project's). Playing shows a picture every step() of them, at view["play_fps"] (the
project's frame rate), so a fine timeline costs nothing more while playing.

播放速度 (set_rate): playing goes at rate times the real speed (0.5: half as fast, 2: twice) -
the clock runs that much faster or slower, pictures that cannot keep up are skipped as ever,
and the sound is made to fit: at its own pitch with 保持音高 (set_keep_pitch, stretch.py), else
resampled, its pitch following like a tape (speed_pcm).

聲音頁 (set_small): its small picture is all that shows, so pictures are drawn at its size and sent as images - no
texture, nothing of the project's size drawn, uploaded or read back - and none at all while it is hidden.

預覽鎖定 (set_locked, previewlock.py): no picture is computed - none drawn, none read ahead, none kept - while
playing, the sound and the playhead go on (skipped says where it is); unlocked, the frame there is drawn at once.
While a video is exported (set_exporting) the same holds, and the RAM preview is off and emptied.

Seek prefetch: when the playhead rests PREFETCH_REST_S after a jump, the video streams the
picture there needs are started and PREFETCH_S of them decoded into memory
(videoreader.Readers.prefetch), so pressing play right after does not stall on ffmpeg starting;
the sound is decoded per clip when the project is set (audiomix), so it is ready already.
"""
import collections
import math
import os
import sys
import threading
import time

import numpy as np

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from .. import framecache, framestore, fx, glrender, gpu, gpuinfo, mltlib, project, proxies, render, sharedgl, startsahead, stillspans, stretch, sysmem, upright, videoreader
from ..i18n import tr
from . import habits
from ..audiomix import CHANNELS, RATE, Mixer

PREVIEW_W = 960            # until the preview reports its size
MIN_W = 160
LEAD = 6                    # pictures of sound kept queued ahead of the picture while playing, at least
SINK_S = 0.5                # seconds of sound the output's buffer holds: room for the lead of a slow picture
LATE_S = 0.06               # the sound heard this far behind the clock: the clock is put back to it
PLAY_SCALES = (1.0, 0.5) if sys.platform == "android" else (1.0,)     # sizes pictures are drawn at while playing (預覽畫質 自動): a tablet that cannot keep up draws them smaller
SCRUB_SOUND_S = 0.04        # 使用習慣「拖動播放頭時播放聲音」: the length of sound heard at each place the stopped playhead comes to
SCRUB_HELD_S = 0.02         # ... none is added while more than this of the last is still to be heard (the sound stays at the pointer)
SCRUB_FADE_S = 0.004        # ... each fades in and out this long (no click where two meet)
SCRUB_IDLE_S = 1.0          # ... and its sound output is closed once nothing was heard this long
SCRUB_S = 0.3               # stopped pictures asked for closer together than this are a drag (of the playhead, of a clip, of a number)
ROUGH_OVER_S = 0.05         # ... and are drawn smaller too when one at its size takes longer than this, till the drag rests
RATES = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 4.0)     # 播放速度 choices
PREFETCH_REST_S = 0.15      # the playhead rests this long after a jump: its video streams start ahead
PREFETCH_S = 0.5            # and decode this much of it into memory
KEPT_OFF = 64 << 20          # ... with the RAM preview off
SCRUB_STEP = 2              # a stopped picture this many frames or fewer from the last is no drag (←/→ held): the frame itself
KEPT_MOST = 1 << 30         # the source pictures kept for dragging take at most this much (and a fifth of the RAM preview's share)
HEARD_AHEAD_S = 0.5         # the sound displays' clock runs on from the last picture at most this long (a picture that hangs)
CACHE_SHARE = 0.25          # RAM 預覽快取: the share of the system's memory its frames may take (設定)
STORE_QUICK_S = 0.004        # what is on disk is looked up at once after an edit when that took less the last time
KEEP_PLAYED = 0.5           # a picture drawn while playing goes into the RAM preview only when it took more than this share of its time on screen
CACHE_BAR_S = 0.1           # the timeline's bar of kept frames is sent at most this often
INPUT_REST_S = 0.4          # drawing ahead waits until the user has left the mouse and the keys alone this long
FPS_SPAN_S = 1.0            # the rate really played is counted over the pictures of this long
FPS_FIRST_S = 0.4           # ... and said once this much of it has been seen
RECENT = 60                 # frames drawn whose times the status bar's mean and slowest are of

# the picture shown last, for the status bar: took: seconds it took to draw (of a kept one, what it took back then; None:
# not known), cached: it came out of the RAM preview, w / h: the canvas's size it was drawn at, gpu: by the GPU
FrameStat = collections.namedtuple("FrameStat", "took cached w h gpu")


def video_ranges(view):
    """{path (its name: upright.picture): [(from, to)]}: the source times, in microseconds, the view's clips show of each video file (proxies.used: what
    is made a proxy of first)."""
    out = {}
    try:
        for c in project.walk_clips(view.get("tracks") or []):
            m = c.get("media") or {}
            if c.get("type") == "video" and m.get("path"):
                a, b = project.source_window(c)
                out.setdefault(upright.picture(m, m["path"]), []).append((int(a), int(b)))
    except Exception:                                    # (a clip this cannot read: the order proxies are made in is all that is lost)
        pass
    return out


def kept_share(limit, on=True):
    """The part of the RAM preview's memory that goes to the source pictures kept for dragging (scrub.Kept); with the RAM
    preview off, a little only (on: whether it is on)."""
    return min(limit // 5, KEPT_MOST if on else KEPT_OFF)


def cache_limit(share=CACHE_SHARE):
    """Bytes the RAM preview may keep: share of the system's memory (2 GB where that is not known; a phone or tablet
    at most 1 GB, its memory being the card's too)."""
    a = sysmem.available()
    total = a[1] if a else 8 << 30
    return int(min(total * share, sysmem.scaled(total, 1 << 30)))


def speed_pcm(pcm, rate, carry=0.0):
    """Interleaved int16 sound played rate times as fast (fewer samples, or more), and the
    fraction of a sample left over (carry: from the last piece, so pieces add up exactly)."""
    a = np.frombuffer(pcm, np.int16).reshape(-1, CHANNELS)
    if rate == 1.0 or not len(a):
        return pcm, carry
    want = len(a) / rate + carry
    n = int(want)
    if n <= 0:
        return b"", want
    at = (np.arange(n) + 0.5) * len(a) / n - 0.5
    src = np.arange(len(a))
    out = np.stack([np.interp(at, src, a[:, ch]) for ch in range(CHANNELS)], axis=1)
    return np.round(out).astype(np.int16).tobytes(), want - n


def alone_pcm(samples, frame, fps):
    """One frame's sound (bytes, as Mixer.mix gives it) out of samples(a, b): float32 mono, a and
    b counted from the start of the timeline at RATE. Both sides the same."""
    out = samples(round(frame * RATE / fps), round((frame + 1) * RATE / fps))
    return np.repeat(np.clip(out * 32768.0, -32768, 32767).astype(np.int16)[:, None], CHANNELS, axis=1).tobytes()


LIVE_FPS = 60.0                       # the most pictures a second of a view that runs by itself (Worker._show_live)
WAKE_LATE_S = 0.02                    # (Windows wakes a thread by a clock of 16 ms)
YIELD_DRAG_FPS = 8.0                  # ... and what is dragged follows at least so often, whatever is left to another program (Worker.set_yields)


class Worker(QObject):
    frameReady = Signal(QImage, int)
    textureReady = Signal(object, int)       # a glrender.GpuFrame, position: the frame stays in the GPU (sharedgl.py)
    thumbsReady = Signal(dict)                      # {effect id: {node id: {output: (w, h, RGBA bytes)}}} the node editor shows
    loaded = Signal(dict)
    failed = Signal(str)
    stateChanged = Signal(bool)
    levels = Signal(float, float)       # left / right peak (0..1) of each played frame
    cacheChanged = Signal(object)       # [(first, end)] runs of frames in the RAM preview at the preview's size
    skipped = Signal(int)               # position: the playhead is there, no picture was computed for it (預覽鎖定)

    def __init__(self):
        super().__init__()
        self.cv = threading.Condition()
        self.view = None            # the project snapshot being shown (set on the worker thread)
        self.want = None            # newest scrub position
        self.new_view = None        # newest project snapshot (view, cache dir)
        self.playing = False
        self.pos = 0
        self.length = 0
        self.quit = False
        self.engine = None          # started on first use, for video pictures only
        self.loop = None            # (first, last) frame: playback stays inside (time selection)
        self.render_w = PREVIEW_W   # width in px the frames are drawn at (the preview's own size)
        self.quality = None         # a fraction of the project's width the frames are drawn at (1, 1/2, 1/4), None: the preview's size
        self.big = False            # the last frame was drawn by part (set_region)
        self.region = None          # the part of the canvas the preview shows (left, top, right, bottom: fractions of it): drawn alone when the canvas is too big to be drawn whole
        self.overflow = 0.0         # the fraction of the canvas drawn round it too (what lies outside the canvas)
        self.t0 = 0.0               # playback clock: when the first picture was due
        self.shown_n = self.audio_n = 0     # pictures shown / sound frames queued since playing began
        self.audio_f = None         # next frame whose sound is to be queued
        self.peaks = {}             # sound frame number -> (left, right) level, shown with its picture
        self.new_output = False     # the sound outputs changed: open the default one again
        self.rate = 1.0             # 播放速度
        self.new_rate = False       # it changed while playing: the clock and the sound start over
        self.rate_carry = 0.0       # (speed_pcm's leftover fraction of a sample)
        self.alone = None           # a sound heard in place of the project's (set_alone)
        self.volume = 1.0           # 預覽音量: the volume of the preview alone (the export never hears it)
        self.keep_pitch = True      # 保持音高: the sound keeps its pitch at other speeds
        self.stretcher = None       # (the stretch.Stretch doing it, from where the sound began)
        self.pending = b""          # the rest of a piece of sound the output had no room for yet
        self.heard = None           # the playing clock as of the last picture: (when it was due, its frame, frames a second, the most it runs on)
        self.sink_bytes = 0         # the size of the output's buffer
        self.scrub = None           # (sink, its device, its buffer's size) of the sound heard while the stopped playhead is moved (_scrub_sound)
        self.scrub_at = 0.0         # when that was last heard
        self.took = 0.0             # seconds a picture takes to draw while playing (smoothed)
        self.play_scale = 1.0       # the fraction of their size pictures are drawn at while playing (PLAY_SCALES)
        self.rough = False          # the stopped picture shown was drawn smaller (a drag): drawn at its size once it rests
        self.approx = False         # the stopped picture shown has a video's key frame in place of its frame (a drag): the frame once it rests
        self.dragging = False       # the stopped picture being drawn follows another closely (SCRUB_S)
        self.in_still = False       # a stopped picture is being drawn (not one played or drawn ahead)
        self.last_still = 0.0       # when the last stopped picture was asked for
        self.last_still_pos = 0     # and the frame it was at
        self.still_took = 0.0       # seconds the last stopped picture drawn at its size took
        self.starts = startsahead.StartsAhead()          # the clips to come, whose streams are opened while playing
        self.asked = []             # video pictures the last stopped picture needed (path, us, w, h)
        self.prefetch = None        # those, to stream ahead once the playhead rests (seek prefetch)
        self.kept_limit = kept_share(cache_limit())             # the source pictures kept for dragging (scrub.py): a part of the RAM preview's share
        self.cache = framecache.FrameCache(cache_limit() - self.kept_limit)       # RAM 預覽快取 (framecache.py), on the worker thread
        self.store = framestore.FrameStore()        # 預覽存到硬碟 (framestore.py), on the worker thread
        self.lossy = False          # the picture shown is one read from the disk (or was): the exact one is drawn once it rests
        self.lossy_at = 0           # the frame that was
        self.store_took = 0.0       # seconds looking up what is on disk took last
        self.exact = False          # that is being drawn: nothing read from the disk will do
        self.holed = False          # a video picture of the frame being drawn could not be had: the frame is not kept on disk
        self.keep_pending = False   # frames of the RAM preview may still have to go to the disk
        self.cache_cfg = None       # (on, draw ahead while resting, share of the memory, on disk too) asked for by the UI, not taken yet
        self.cache_on = True
        self.cache_idle = True      # the frames after the playhead are drawn ahead while it rests
        self.cache_gen = fx.generation
        self.fill_pending = False   # frames are still to be drawn ahead (once the playhead rests)
        self.input_at = 0.0         # when the user last pressed, dragged, wheeled or typed (user_input)
        self.bar_at = 0.0           # when the timeline's bar was last sent
        self.bar_sent = None
        # what the status bar reads (plain values, written here and read on the UI thread whenever it likes: no signals)
        self.stat = None            # FrameStat of the picture shown last
        self.card = None            # the GL_RENDERER the pictures are drawn on (prewarm.py compiles for that card alone)
        self.recent = None          # (how many, mean, slowest) seconds of the frames drawn lately
        self.real_fps = None        # pictures a second really shown while playing
        self.filling = None         # (frame, how many gone through, of how many) while drawing ahead
        self._times = collections.deque(maxlen=RECENT)
        self._shown_at = collections.deque()        # when the last pictures were shown while playing
        self.drop_request = None    # "all": forget the RAM preview, "here": draw the picture stopped at again
        self.side = {}              # key -> job(renderer): pictures drawn for something other than the preview (queue_side)
        self.side_busy = False
        self.locked = False         # 預覽鎖定: no picture is computed
        self.exporting = False      # a video is being exported: no picture is computed, none kept
        self.live_at = None         # when the clock of a view that runs by itself (view["live"]) began
        self.live_due = 0.0         # when its next picture is due
        self.clock_of = (None, False)                    # (the view last looked at, shows_clock of it: _clock)
        self.live_on = True         # (set_live: off while nobody sees it)
        self.yields = None          # (set_yields)
        self.rest_until = 0.0       # no picture of such a view is begun before this: the card is left to the other program ...
        self.ask_until = 0.0        # ... but one that is asked for (a drag) already from here on
        self.small = None           # only a small view shows the picture (set_small): its width in px, 0: nothing does

    # called from the UI thread -----------------------------------------------------------
    def set_view(self, view, cache_dir):
        """Show a new project state (after an edit, or a live drag) from the next frame."""
        with self.cv:
            self.new_view = (view, cache_dir)
            self.cv.notify()

    def request_seek(self, pos):
        """Go to frame pos. It is kept inside the timeline where it is used (after a new view that came with it: a seek just
        after an edit that made the timeline longer, or after opening a project, used to be cut to the old length here)."""
        with self.cv:
            self.want = max(0, pos)
            self.cv.notify()

    def set_render_width(self, w):
        """Draw frames at w px wide (the size the preview shows them at; never above the
        project's own size). A stopped picture is redrawn at once."""
        w = max(MIN_W, int(w))
        with self.cv:
            if abs(w - self.render_w) < 8:
                return
            self.render_w = w
            if not self.playing and self.view is not None and self.want is None:
                self.want = self.pos
                self.cv.notify()

    def set_quality(self, q):
        """Draw frames at q times the project's size (1, 0.5, 0.25), or at the size the preview shows them (None).
        A stopped picture is redrawn at once."""
        with self.cv:
            if q == self.quality:
                return
            self.quality = q
            if not self.playing and self.view is not None and self.want is None:
                self.want = self.pos
                self.cv.notify()

    def set_region(self, region):
        """The part of the canvas the preview shows now, (left, top, right, bottom) as fractions of the canvas (they may reach past it).
        Only a canvas too big for the card's textures is drawn by part; a stopped picture is redrawn at once then."""
        with self.cv:
            if region == self.region:
                return
            self.region = region
            if self.big and not self.playing and self.view is not None and self.want is None:
                self.want = self.pos
                self.cv.notify()

    def set_overflow(self, margin):
        """Draw margin (a fraction of the canvas) more round the canvas, or 0 for the canvas alone. A stopped picture is redrawn at once."""
        with self.cv:
            if margin == self.overflow:
                return
            self.overflow = margin
            if not self.playing and self.view is not None and self.want is None:
                self.want = self.pos
                self.cv.notify()

    def set_cache(self, on, idle, share, disk=False):
        """RAM 預覽快取: keep the frames drawn (on), draw the next ones while the playhead rests (idle), in up to share
        of the system's memory; disk: the slow ones also in the project's cache (framestore.py)."""
        with self.cv:
            self.cache_cfg = (bool(on), bool(idle), float(share), bool(disk))
            self.cv.notify()

    def clear_cache(self, disk=True):
        """Forget every frame of the preview, in memory and (disk) on disk."""
        with self.cv:
            self.drop_request = "all" if disk or self.drop_request == "all" else "memory"
            self.cv.notify()

    def recompute_frame(self):
        """Draw the frame stopped at again from nothing (its kept picture and the node effects' kept ones go)."""
        with self.cv:
            if not self.playing and self.drop_request is None:
                self.drop_request = "here"
                self.cv.notify()

    def queue_side(self, key, job):
        """Have job(renderer) run on this thread, between two of the preview's pictures: a picture
        drawn for something else (the project's thumbnail) by the preview's own renderer, so the
        interface does not wait and no second one is made. One waiting under the same key is
        replaced. While playing or exporting it waits; the program closing runs what waits."""
        with self.cv:
            self.side[key] = job
            self.cv.notify()

    def side_pending(self):
        return bool(self.side) or self.side_busy

    def _side_due(self):
        return bool(self.side) and not (self.playing or self.exporting)

    def _run_side(self, jobs):
        for job in jobs:
            try:
                with gpu.ui_lock:
                    job(self.renderer)
            except Exception as exc:
                self.failed.emit(f"{type(exc).__name__}: {exc}")
        self.side_busy = False

    def set_locked(self, on):
        """預覽鎖定: while on, no picture is computed. Off again, the frame at the playhead is drawn at once."""
        with self.cv:
            if on == self.locked:
                return
            self.locked = bool(on)
            if not on:
                self.fill_pending = True
                if not self.playing and self.view is not None and self.want is None:
                    self.want = self.pos
            self.cv.notify()

    def set_exporting(self, on):
        """While a video is exported the RAM preview is off and what it kept is let go (the export has the memory and
        the card), and no picture is computed. Over, it all comes back: the frame at the playhead is drawn."""
        with self.cv:
            if on == self.exporting:
                return
            self.exporting = bool(on)
            proxies.hold(on)                            # (the export has the card and the processor: no proxy meanwhile)
            if on:
                self.drop_request, self.stat = "all", None
            else:
                self.fill_pending = True
                if not self.playing and self.view is not None and self.want is None:
                    self.want = self.pos
            self.cv.notify()

    def set_small(self, w):
        """All that shows the picture is a small view (the 聲音 page's): frames are drawn w px wide, as images - or not
        at all (w 0: nothing shows them). None: as usual again. A stopped picture is redrawn at once."""
        w = None if w is None else 0 if w <= 0 else max(MIN_W, int(w))
        with self.cv:
            if w == self.small:
                return
            self.small = w
            if w != 0:
                self.fill_pending = True
                if not self.playing and self.view is not None and self.want is None:
                    self.want = self.pos
            self.cv.notify()

    def set_live(self, on):
        """Whether a view that runs by itself (view["live"]: KiaseLive's scenes, which have no end) is drawn on and on."""
        with self.cv:
            self.live_on = bool(on)
            self.cv.notify()

    def set_yields(self, to):
        """How much of the graphics card a view that runs by itself leaves to another program that needs it (KiaseLive: OBS does not get its
        frames). to: (pictures a second at the most - 0: any -, the share of the time it draws at the most), None: nothing."""
        with self.cv:
            self.yields = to
            self.rest_until = self.ask_until = 0.0
            self.cv.notify()

    def _rest(self, began):
        """A picture of such a view was drawn since `began`: how long the card is left alone now."""
        if self.yields:
            fps, share = self.yields
            took = (time.monotonic() - began) / share

            def then(due, fps):                          # (a wait lasts a few ms longer than asked for: that is not added to the next one)
                return (due if 0 <= began - due < WAKE_LATE_S else began) + max(1.0 / fps if fps else 0.0, took)
            self.rest_until = then(self.rest_until, fps)
            self.ask_until = then(self.ask_until, fps and max(fps, YIELD_DRAG_FPS))

    def _resting(self):
        """Seconds until a picture that was asked for may be drawn (0: now)."""
        return max(0.0, self.ask_until - time.monotonic()) if self.yields and self._live() else 0.0

    def _live_in(self):
        """Seconds until the next picture of a view that runs by itself. (Not held off while the mouse is at work: seen to stand still 50
        times in five minutes, that was worse than what it won.)"""
        return max(self.live_due, self.rest_until) - time.monotonic()

    def _live(self):
        return bool(self.live_on and not self.playing and self.view is not None and self.view.get("live") and not self.frozen())

    def _show_live(self):
        """The picture of now of a view that runs by itself; the playhead stays where it is. Late, the next is due from now."""
        self.live_due = max(self.live_due + 1.0 / min(LIVE_FPS, self._play_fps(), self.view.get("live_fps") or LIVE_FPS), time.monotonic())
        began = time.monotonic()
        self._show(self.pos)
        self._rest(began)

    def frozen(self):
        """Whether no picture is to be computed now."""
        return self.locked or self.exporting or self.small == 0

    def user_input(self):
        """The mouse or a key is at work: drawing ahead holds off (it takes the interpreter's lock for most of each
        frame, and the interface, which runs under the same lock, repainted three times slower beside it)."""
        self.input_at = time.monotonic()

    def _input_going(self):
        return time.monotonic() - self.input_at < INPUT_REST_S

    def at_work(self):
        """Whether the user or the preview is busy now: playing, exporting, the mouse or keys, a picture asked for."""
        return bool(self.playing or self.exporting or self.want is not None or self.new_view is not None
                    or self._input_going())

    def set_loop(self, span):
        """Loop playback inside frames (first, last), or None (FL Studio's time selection)."""
        with self.cv:
            self.loop = span

    def set_playing(self, on):
        with self.cv:
            self.playing = on and self.length > 0
            if self.playing and self.loop and not self.loop[0] <= self.pos <= self.loop[1]:
                self.pos = self.loop[0]                 # start at the selection
            elif self.playing and self.pos >= self.length - 1:
                self.pos = 0
            self.cv.notify()

    def set_rate(self, rate):
        """Play at rate times the real speed (RATES), from now on."""
        with self.cv:
            self.rate = max(0.05, float(rate))
            self.new_rate = True
            self.cv.notify()

    def set_alone(self, samples):
        """Play samples (alone_pcm's; called on this player's thread) instead of what the project
        sounds like; None: the project again. What is queued already is still heard."""
        self.alone = samples

    def set_volume(self, v):
        """預覽音量: the preview's sound times v (linear), apart from the project's master volume."""
        self.volume = max(0.0, float(v))

    def set_keep_pitch(self, on):
        """保持音高 at other speeds (else the pitch follows the speed, like a tape)."""
        with self.cv:
            self.keep_pitch = bool(on)
            self.new_rate = True
            self.cv.notify()

    def outputs_changed(self):
        """A sound device came or went (or the default changed): playing goes on there."""
        with self.cv:
            self.new_output = True
            self.cv.notify()

    def stop(self):
        with self.cv:
            self.quit = True
            self.cv.notify()

    # worker thread -----------------------------------------------------------------------
    def _video_or_hole(self, path, us, w, h):
        """_video, and whether there was one (holed)."""
        img = self._video(path, us, w, h)
        self.holed = self.holed or img is None
        return img

    def _video(self, path, us, w, h):
        """A video picture: from a streaming reader while playing (videoreader.py), from the
        engine for a single jump."""
        if not self.playing:
            self.asked.append((path, us, w, h))
        self.readers.yuv = glrender.draws_yuv(self.renderer)
        if self.in_still:
            if self.dragging:                           # a drag: what is there at once - the key frame before it at worst (scrub.py)
                got = self.readers.scrub(path, us, w, h)
                if got is not None:
                    if not got[1]:
                        self.approx = True              # (the frame itself once the drag rests)
                        tw = getattr(self.renderer, "tween", None)
                        if tw is not None:
                            tw.rough = True             # (補格 / backwards play: not kept)
                    return got[0]
            else:
                img = self.readers.kept_at(path, us, w, h)
                if img is not None:
                    return img
        img = self.readers.get(path, us, w, h)
        if img is None:
            if not mltlib.ENABLED:
                self.failed.emit(tr("讀不到影片畫面：{v}").format(v=os.path.basename(upright.path_of(path))))
                return None
            try:
                if self.engine is None:
                    from ..client import EngineClient
                    self.engine = EngineClient(3840, 2160)          # the engine sends pictures at their own size (4K fits)
                px, ew, eh = self.engine.media_frame(path, us, self.view["fps"], w, h)
                img = QImage(px, ew, eh, ew * 4, QImage.Format_RGBA8888).copy()
            except Exception as exc:
                self.failed.emit(tr("影片畫面：{exc}").format(exc=exc))
                return None
        if self.in_still:
            self.readers.keep(path, us, w, h, img)      # (dragged back over, it is there)
        return img

    @Slot()
    def run(self):
        self.view, self.renderer, self.mixer = None, self._renderer(), None
        self.readers = self._readers()
        sink = out = None
        was_playing = False
        while True:
            with self.cv:
                while not (self.quit or self.playing or was_playing or self.cache_cfg is not None or self.drop_request or self._side_due()):
                    if self.new_view or self.want is not None:
                        left = self._resting()
                        if left <= 0:
                            break
                        self.cv.wait(left)              # (the newest of what is asked for meanwhile is drawn then)
                        continue
                    if self._live():
                        left = self._live_in()
                        if left <= 0:
                            break
                        self.cv.wait(left)
                        continue
                    later = self.prefetch or self.rough or self.approx or self.lossy or self.fill_pending or self.keep_pending or self.scrub
                    if later and not self.cv.wait(PREFETCH_REST_S):
                        break                           # resting there: stream ahead, the picture at its size, frames drawn ahead (below)
                    if not later:
                        self.cv.wait()
                if self.quit:
                    break
                jobs = []
                if self._side_due():
                    jobs, self.side, self.side_busy = list(self.side.values()), {}, True
                cfg, self.cache_cfg = self.cache_cfg, None
                drop, self.drop_request = self.drop_request, None
                if drop == "here" and not self.playing and self.want is None and self.view is not None:
                    self.want = self.pos
                rest = not (self.new_view or self.want is not None or self.playing or was_playing)
                new, self.new_view = self.new_view, None
                want, self.want = self.want, None
                moved_output, self.new_output = self.new_output, False
                new_rate, self.new_rate = self.new_rate, False
                playing = self.playing
            if playing or want is not None:
                proxies.activity()                      # (no proxy is encoded while the preview plays or the playhead moves)
            if playing:
                self.approx = False                     # (played frames are the frames: a drag's key frames are over)
            if cfg is not None:
                self.cache_on, self.cache_idle = cfg[0], cfg[1]
                self.kept_limit = kept_share(cache_limit(cfg[2]), cfg[0])
                self.readers.kept.set_limit(self.kept_limit)
                self.cache.set_limit(cache_limit(cfg[2]) - self.kept_limit if cfg[0] else 0)
                self.store.on = cfg[0] and cfg[3]
                self.fill_pending = self.keep_pending = True
                self._send_bar(force=True)
            if drop:
                try:
                    self._forget(drop)
                except Exception as exc:
                    self.failed.emit(f"{type(exc).__name__}: {exc}")
            if jobs:
                self._run_side(jobs)
            if rest and self._live():
                try:
                    self._show_live()
                except Exception as exc:
                    self.live_due = time.monotonic() + 1.0
                    self.failed.emit(f"{type(exc).__name__}: {exc}")
                continue
            if rest:
                if (self.rough or self.approx or self.lossy) and self.view is not None:   # (a drag's smaller picture, key frames, a JPEG: now at its size, the frames themselves)
                    self.exact = self.lossy
                    if self.lossy:
                        self.pos = self.lossy_at            # (playing stopped after it: the frame shown, not the one that was next)
                    try:
                        self._show_still(sharp=True)
                    except Exception as exc:
                        self.rough = self.approx = self.lossy = False
                        self.failed.emit(f"{type(exc).__name__}: {exc}")
                    finally:
                        self.exact = False
                if self.scrub is not None and time.monotonic() - self.scrub_at > SCRUB_IDLE_S:
                    self._close_scrub()
                self._prefetch()
                try:
                    self._follow_store()
                    self._keep_on_disk()
                    self._fill_ahead()
                except Exception as exc:
                    self.fill_pending = self.keep_pending = False
                    self.failed.emit(tr("RAM 預覽：{name}: {exc}").format(name=type(exc).__name__, exc=exc))
                continue
            try:
                if new and new[0] is None:                      # (the project was closed: nothing to show or hear)
                    self.view = self.mixer = None
                    self.cache.clear()
                    self.readers.close()
                    self.readers = self._readers()
                    self.length = self.pos = 0
                    self.stat = self.recent = self.real_fps = self.filling = None
                    self.asked, self.prefetch, self.rough, self.fill_pending = [], None, False, False
                    self.approx = self.lossy = self.keep_pending = False
                    want = None
                    self._send_bar(force=True)
                elif new:
                    view, cache = new
                    first = self.view is None
                    self.view = view
                    self.cache.set_view(view, fx.generation)
                    self.cache_gen = fx.generation
                    self.fill_pending = self.keep_pending = True
                    self.cache_dir = self.renderer.cache_dir = cache
                    if first or self.store_took < STORE_QUICK_S:       # (else once it rests: not for every step of a drag)
                        self._follow_store()
                    self._send_bar()
                    self.readers.proxy_dir = os.path.join(cache, "proxy") if cache else None     # 預覽代理檔 (proxies.py)
                    proxies.used(video_ranges(view))
                    if self.mixer is None or self.mixer.dir != os.path.join(cache, "audio"):   # (設定 > 緩存位置)
                        self.mixer = Mixer(cache)
                    self.mixer.set_view(view)
                    self.length = render.frame_count(view)
                    if first or self.pos >= self.length:
                        self.pos = min(self.pos, self.length - 1)
                    self.loaded.emit({"length": self.length, "fps": view["fps"],
                                      "width": view["width"], "height": view["height"]})
                    if want is None and not playing:
                        want = self.pos
                if playing != was_playing or want is not None or moved_output or new_rate:
                    self.heard = None                           # (the clock starts over: nothing to count from yet)
                if playing != was_playing:
                    self._restart_fps()
                    if playing:
                        self._close_scrub()
                        self._follow_store()
                        sink, out = self._start_sink(sink)
                        self.t0 = time.monotonic()
                        self.shown_n = self.audio_n = 0
                        self.audio_f, self.peaks, self.rate_carry, self.stretcher, self.pending = None, {}, 0.0, None, b""
                    else:
                        sink = out = self._stop_sink(sink)
                        if self.play_scale != 1.0 and want is None:
                            want = self.pos                     # (the pictures were drawn smaller: where it stops, at its size)
                    was_playing = playing
                    self.stateChanged.emit(playing)
                elif playing and (want is not None or moved_output or new_rate):
                    # a jump while playing, another sound device or speed: sound and clock start over
                    self._restart_fps()
                    sink, out = self._start_sink(sink)
                    self.t0 = time.monotonic()
                    self.shown_n = self.audio_n = 0
                    self.audio_f, self.peaks, self.rate_carry, self.stretcher, self.pending = None, {}, 0.0, None, b""
                moved = False
                if want is not None:
                    moved = min(want, self.length - 1) != self.pos
                    self.pos = min(want, self.length - 1)
                    if self.mixer is not None and self.view is not None:
                        self.mixer.at_frame(self.pos, self.view["fps"])      # (a long sound is filled from here first)
                self.fill_pending = True                # (once it rests again: draw ahead from where it is)
                if self.view is None:
                    continue
                if playing:
                    self._play_one(out, sink)
                elif want is not None:
                    try:
                        if moved:
                            self._scrub_sound()
                    finally:
                        began = time.monotonic()
                        self._show_still()
                        if self._live():
                            self._rest(began)
            except Exception as exc:
                self.failed.emit(f"{type(exc).__name__}: {exc}")
                with self.cv:
                    self.playing = False
        self._stop_sink(sink)
        self._close_scrub()
        self.side, jobs = {}, list(self.side.values())          # (a save just before closing)
        self._run_side(jobs)
        self.readers.close()
        self.store.close()
        if self.engine:
            self.engine.close()

    def _forget(self, what):
        if what in ("all", "memory"):
            self.cache.clear()
            if what == "all":
                self.store.clear()
            self.store.view = None                      # (looked up again: _follow_store)
            self.readers.kept.clear()
            self.fill_pending = True
        else:
            self.cache.forget(self.pos)
            if self._stored():
                key = self._cache_key(*self._geometry())
                if key is not None:
                    self.store.forget(self.pos, key, self.cache._span(self.pos))
            graphs = getattr(self.renderer, "graph_cache", None)
            if graphs is not None:
                with gpu.ui_lock, self.renderer.gl.ctx:
                    graphs.clear()
        self._send_bar(force=True)

    def _timed(self, took):
        """A frame was drawn in `took` seconds."""
        self._times.append(took)
        self.recent = (len(self._times), sum(self._times) / len(self._times), max(self._times))

    def _restart_fps(self):
        self._shown_at.clear()
        self.real_fps = None

    def _count_fps(self, now):
        """A picture was shown at `now` while playing: the rate over the last FPS_SPAN_S (over the last two
        pictures when they are further apart than that)."""
        at = self._shown_at
        at.append(now)
        while len(at) > 2 and now - at[1] >= FPS_SPAN_S:
            at.popleft()
        span = now - at[0]
        if span >= FPS_FIRST_S:
            self.real_fps = (len(at) - 1) / span

    def _prefetch(self):
        """Seek prefetch: the playhead rests after a jump - start the video streams it shows from
        there and decode PREFETCH_S ahead (given up as soon as anything else comes in)."""
        todo, self.prefetch = self.prefetch or [], None
        if self.frozen():
            return
        stop = lambda: bool(self.new_view or self.want is not None or self.playing or self.quit)
        for path, us, w, h in todo:
            try:
                self.readers.prefetch(path, us, w, h, PREFETCH_S, stop)
            except Exception:                           # (a stream that cannot start: the engine is used, as before)
                pass

    def _readers(self):
        r = videoreader.Readers(preview=True)
        r.kept.set_limit(self.kept_limit)
        r.kept.low_memory = self._low_memory            # (short of memory: half of what it keeps goes, as the RAM preview's)
        return r

    def _renderer(self):
        """The GPU compositor when GPU acceleration is on (and works here), else QPainter."""
        r = glrender.make(self._video_or_hole, shared=sharedgl.ENABLED) if gpu.enabled else render.Renderer(self._video_or_hole)
        r.cache_dir = getattr(self, "cache_dir", None)           # (the sound an Audio Visualizer looks at)
        if isinstance(r, glrender.GLRenderer):
            try:
                with r.gl.ctx:
                    self.card = r.gl.ctx.info.get("GL_RENDERER")
                    gpuinfo.note("preview", r.gl.ctx.info)
            except Exception:
                self.card = None
        else:
            gpuinfo.note("preview", None)
        return r

    def _start_sink(self, old):
        """(sink, its device to write to): a new sound output on the default device as it is
        now (old is stopped first), with room for SINK_S of sound, and for LEAD frames and a
        few more: a buffer shorter than the lead (30 fps: 6 frames are 200 ms) kept every
        picture late, so most were skipped (~8 fps). Without a sound device it plays
        silently: (None, None)."""
        self._stop_sink(old)
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            return None, None
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(CHANNELS)
        fmt.setSampleFormat(QAudioFormat.Int16)
        sink = QAudioSink(device, fmt)
        per_frame = RATE * CHANNELS * 2 / max(1.0, self._play_fps() * self.rate)     # (one picture's sound)
        size = max(int(RATE * CHANNELS * 2 * SINK_S), int(per_frame * (LEAD + 3)))
        sink.setBufferSize(size)
        out = sink.start()
        got = sink.bufferSize() if hasattr(sink, "bufferSize") else 0      # (the size the device gave, which may be another)
        self.sink_bytes = got if got > 0 else size
        return (sink, out) if out is not None else (None, None)

    @staticmethod
    def _stop_sink(sink):
        if sink is not None:
            sink.stop()
            # this thread runs no Qt event loop (run() never returns to it), and a sound output tidies up after itself through
            # events posted to its own thread: never delivered, every play / stop left ~18 of the system's handles open (Windows:
            # measured, and none with this). Only this thread's events - on the UI thread its own loop delivers them.
            app = QCoreApplication.instance()
            if app is not None and QThread.currentThread() is not app.thread():
                QCoreApplication.sendPostedEvents(None, 0)
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        return None

    def _close_scrub(self):
        if self.scrub is not None:
            self._stop_sink(self.scrub[0])
            self.scrub = None

    def _scrub_sound(self):
        """使用習慣「拖動播放頭時播放聲音」(habits.state["scrub_sound"]): the stopped playhead came to another frame -
        SCRUB_SOUND_S of the sound from there is heard, as DaVinci Resolve does while its playhead is dragged. Its
        output stays open between them (SCRUB_IDLE_S); a piece is left out while the last is still to be heard, so
        the sound never falls behind the pointer."""
        if not habits.state.get("scrub_sound") or self.exporting or self.mixer is None or not 0 <= self.pos < self.length:
            return
        if self.scrub is None:
            kept = self.sink_bytes
            sink, out = self._start_sink(None)
            size, self.sink_bytes = self.sink_bytes, kept
            if sink is None:
                return
            self.scrub = (sink, out, size)
        sink, out, size = self.scrub
        self.scrub_at = time.monotonic()
        if size - sink.bytesFree() > RATE * CHANNELS * 2 * SCRUB_HELD_S:
            return
        fps = self.view["fps"]
        n = max(1, round(SCRUB_SOUND_S * fps))              # frames heard
        alone = self.alone
        pcm = self.mixer.mix(self.pos / n, fps / n) if alone is None else alone_pcm(alone, self.pos / n, fps / n)
        a = np.frombuffer(pcm, np.int16).reshape(-1, CHANNELS).astype(np.float32) * self.volume
        k = min(len(a) // 2, int(RATE * SCRUB_FADE_S))
        if k:
            ramp = np.linspace(0.0, 1.0, k, dtype=np.float32)[:, None]
            a[:k] *= ramp
            a[-k:] *= ramp[::-1]
        out.write(np.clip(a, -32768, 32767).astype(np.int16).tobytes())

    def _geometry(self):
        """(w, h, margin, region) a frame is drawn at now; sets self.big (the canvas is drawn by part)."""
        v, small = self.view, self.small
        if small:                                       # (the small view's own size, whatever 預覽畫質 says)
            w, margin = max(2, min(small, v["width"])), 0.0
        else:
            w = max(2, round(v["width"] * self.quality)) if self.quality else max(2, min(self.render_w, v["width"]))
            if not self.quality:
                w = max(2, round(w * (self.play_scale if self.playing else PLAY_SCALES[-1] if self.rough else 1.0)))
            margin = self.overflow
        h = max(2, round(w * v["height"] / v["width"]))
        try:
            limit = int(self.renderer.gl.ctx.info["GL_MAX_TEXTURE_SIZE"])       # (a picture wider than the card's textures cannot be drawn: a compound of another, huge, size)
        except Exception:
            limit = 0
        region = None
        self.big = False
        if limit > 0 and max(w, h) * (1 + 2 * margin) > limit:
            self.big = True
            r = self.region
            if r:                                        # only what the preview shows, a little more round it, at the size asked for
                pad = 0.04 * max(r[2] - r[0], r[3] - r[1])
                region = (max(r[0] - pad, -margin), max(r[1] - pad, -margin), min(r[2] + pad, 1 + margin), min(r[3] + pad, 1 + margin))
                if region[2] <= region[0] or region[3] <= region[1]:
                    region = None
            span = max((region[2] - region[0]) * w, (region[3] - region[1]) * h) if region else max(w, h) * (1 + 2 * margin)
            if span > limit:                             # (a view too big for one frame: the whole is drawn smaller)
                k = limit / span
                w, h = max(2, int(w * k)), max(2, int(h * k))
        return w, h, margin, region

    def _cache_key(self, w, h, margin, region):
        """The RAM preview's geometry of a frame drawn so, or None when such frames are not kept: a canvas drawn by
        part, a smaller picture of a drag or of a tablet that cannot keep up, the node editor's thumbnails wanted
        (they come from drawing the frame)."""
        if not self.cache_on or self.exporting or region is not None or self.rough or (self.playing and self.play_scale != 1.0) \
                or self.view.get("thumbs") or self._clock():
            return None
        if fx.generation != self.cache_gen:              # (a filter's file changed: the frames drawn with it are old)
            self.cache.clear()
            self.cache_gen = fx.generation
        return (w, h, margin, isinstance(self.renderer, glrender.GLRenderer))

    def _clock(self):
        """Whether the view shows the computer's clock: no picture of it is kept."""
        if self.clock_of[0] is not self.view:
            self.clock_of = (self.view, stillspans.shows_clock(self.view))
        return self.clock_of[1]

    def _shared(self):
        return sharedgl.ENABLED and not self.small and getattr(getattr(self.renderer, "gl", None), "shared", False)

    def _skip(self, pos):
        """In place of _show while nothing is to be computed: only where the playhead is is told. What was kept may
        have just been let go by an edit, so the timeline's bar is sent all the same."""
        self.stat, self.rough, self.prefetch = None, False, None
        self.approx = self.lossy = False
        self.skipped.emit(pos)
        self._send_bar()

    def _show(self, pos):
        if self.frozen():
            self._skip(pos)
            return
        v = self.view
        if gpu.enabled != isinstance(self.renderer, glrender.GLRenderer):     # the 設定 switch changed
            self.renderer = self._renderer()
        w, h, margin, region = self._geometry()
        key = self._cache_key(w, h, margin, region)
        at = pos
        if v.get("live") and not self.playing:           # (it runs by itself: the picture is of now, not of the playhead)
            now = time.monotonic()
            if self.live_at is None:
                self.live_at = now
            at, key = int((now - self.live_at) * v["fps"]), None
        span = self.cache._span(pos)
        kept = self.cache.get(pos, key) if key is not None else None
        unsure = None
        if self.exact and key is not None and self._stored():
            unsure = kept if kept is not None else self.store.get(pos, key, span)       # (what the disk has: looked at below)
        if self.exact and kept is not None and framestore.is_lossy(kept):
            kept = None
            self.cache.forget(pos)                       # (the exact one takes its place)
        if kept is None and key is not None and not self.exact and self._stored():
            kept = self.store.get(pos, key, span)
            if kept is not None and self.cache.room_for(kept.sizeInBytes()):
                self.cache.put(pos, key, kept, self._low_memory)
        if self.playing and key is not None and self._stored():
            nexts = [(p, self.cache._span(p)) for p in (self._next(pos, i * self.step()) for i in range(1, framestore.AHEAD + 1))]
            self.store.ahead([(p, s) for p, s in nexts if not self.cache.has(p, key)], key)
        self.lossy, self.lossy_at = kept is not None and framestore.is_lossy(kept), pos
        self.holed = False
        shown = img = took = None
        self.readers.next_frame()
        if self.playing:
            self.starts.look(self.readers, v, pos, w / v["width"], self.renderer.tween, self.loop[1] if self.loop else None,
                             (lambda f: self._has(f, key)) if key is not None else None)
        with gpu.ui_lock:                                # (the layer list renders thumbnails on the UI thread: never both at once)
            if kept is not None:
                img = kept
                if self._shared():
                    try:
                        shown = self.renderer.gpu_frame_of(kept, margin)
                    except Exception:
                        shown = None
            else:
                began = time.monotonic()                     # (without the wait for the lock)
                self.renderer.hurry = self.playing and not self.exporting     # (a playing frame does not wait for a picture's bigger level: render.Renderer.image)
                try:
                    if self._shared():
                        try:
                            shown = self.renderer.render_gpu(v, at, w, h, margin, region)
                        except Exception as exc:                 # (no way to show textures here: pictures from now on)
                            sharedgl.ENABLED = False
                            self.failed.emit(tr("預覽直接用 GPU 貼圖失敗，改用一般方式：{exc}").format(exc=exc))
                    if shown is None:
                        img = self.renderer.render(v, at, w, h, margin=margin, region=region) if margin or region else self.renderer.render(v, at, w, h)
                        img.setText("margin", repr(margin))          # (the preview needs to know where the canvas is in it)
                finally:
                    self.renderer.hurry = False
                took = time.monotonic() - began              # (both wait for the GPU to be done)
                if img is not None:
                    img.setText("took", repr(took))
                if key is not None and self._worth_keeping(took) and not self.approx and not self.renderer.stood_in:      # (a key frame in place of a frame is not the frame's picture; nor is a picture's smaller level in place of its own)
                    keep = img if shown is None else self.renderer.read_frame(shown)
                    keep.setText("took", repr(took))
                    keep.setText("margin", repr(margin))
                    if self.holed or self.renderer.errors:
                        keep.setText("holed", "1")               # (not one for the disk)
                    if unsure is not None and not keep.text("holed") and framestore.is_lossy(unsure) and not framestore.alike(unsure, keep):
                        self._distrust()
                    self.cache.put(pos, key, keep, self._low_memory)
                    self.keep_pending = True
        if kept is not None:
            took = self._took_of(kept)
        else:
            self._timed(took)
        self.stat = FrameStat(took, kept is not None, w, h, isinstance(self.renderer, glrender.GLRenderer))
        if shown is not None:
            self.textureReady.emit(shown, pos)
        else:
            self.frameReady.emit(img, pos)
        if kept is None and self.renderer.thumbs:
            self.thumbsReady.emit(self.renderer.thumbs)
        if not self.playing:
            self.prefetch = list(self.asked)            # (streamed ahead if the playhead rests here)
        if self.renderer.errors:
            self.failed.emit(tr("；").join(dict.fromkeys(self.renderer.errors)))
            self.renderer.errors.clear()
        self._send_bar()

    def _worth_keeping(self, took):
        """Whether a picture just drawn in `took` seconds goes into the RAM preview. While playing, one drawn well within
        its time on screen (KEEP_PLAYED) is not: drawing it again is as quick as taking it from memory. Every one was
        kept - a plain long video played took 240 MB a second (a 1080p picture is 8 MB, and read back from the GPU
        for it), filled the RAM preview's 4 GB (of a 16 GB laptop with about that much free) in 17 s. A stopped picture (a jump, a drag) is kept as ever."""
        if not self.playing:
            return True
        return took >= KEEP_PLAYED / (self._play_fps() * self.rate)     # (a picture is on screen 1 / play_fps, whatever the editor's frames)

    @staticmethod
    def _took_of(img):
        """The seconds a kept picture took to draw, or None."""
        try:
            return float(img.text("took"))
        except ValueError:
            return None

    @staticmethod
    def _low_memory(more=0):
        """Whether the system is short of memory (with `more` bytes more taken): below 8 % of it, 768 MB to 2 GB."""
        return sysmem.low(more)

    def _send_bar(self, force=False):
        """The timeline's bar of the frames kept (at most every CACHE_BAR_S)."""
        if self.view is None or not (force or self.cache.changed):
            return
        now = time.monotonic()
        if not force and now - self.bar_at < CACHE_BAR_S:
            return
        self.bar_at = now
        self.cache.changed = False
        try:
            key = self._cache_key(*self._geometry())
        except Exception:
            key = None
        have = self.cache.positions(key) if key is not None else []
        if key is not None and self._stored():
            have = set(have).union(self.store.positions(key, self.cache.still))
        bar = framecache.runs(have, self.step())
        if bar != self.bar_sent:
            self.bar_sent = bar
            self.cacheChanged.emit(bar)

    def _stored(self):
        """Whether what is on disk is known for the view shown."""
        return self.store.on and self.store.view is self.view and self.view is not None

    def _has(self, pos, key):
        return self.cache.has(pos, key) or (self._stored() and self.store.has(pos, key, self.cache._span(pos)))

    def _follow_store(self):
        """Have the frames on disk looked up for the view shown."""
        if not self.store.on or self.view is None or self._stored() or self.view.get("live"):
            return
        began = time.monotonic()
        self.store.follow(self.view, self.cache, self.cache_dir)
        self.store_took = time.monotonic() - began
        self._tell_store()
        self._send_bar(force=True)

    def _distrust(self):
        """The frame drawn again is not what the disk had for it: all it has for this view goes, there and in memory."""
        self.store.distrust()
        for p in [p for p, (_k, img, _n) in self.cache.frames.items() if framestore.is_lossy(img)]:
            self.cache.drop(p, p + 1)
        self.fill_pending = True

    def _tell_store(self):
        """Say, once, why frames are not kept on disk any more."""
        exc, self.store.error = self.store.error, None
        if exc == "full":
            self.failed.emit(tr("預覽存到硬碟：沒有空間了，之後畫的畫面先不存"))
        elif exc is not None:
            self.failed.emit(tr("預覽存到硬碟：{exc}").format(exc=exc))

    def _keep_on_disk(self):
        """While the playhead rests: write the frames of the RAM preview that were slow to draw. Anything asked for, or the user
        at work, stops it (it goes on once that is over)."""
        if not self.keep_pending or not self._stored() or self.exporting:
            self.keep_pending = False                    # (the next view, or 設定, asks again)
            return
        for pos, (key, img, _n) in list(self.cache.frames.items()):
            if self._busy() or self._input_going():
                return
            self._write(pos, key, img)
        self.keep_pending = False
        self._tell_store()

    def _write(self, pos, key, img):
        took = self._took_of(img)
        if framestore.is_lossy(img) or img.text("holed") or not self.store.wants(pos, key, took, self.cache._span(pos)):
            return
        self.store.put(pos, key, img, took, key[2])

    def _busy(self):
        return bool(self.quit or self.new_view or self.want is not None or self.playing or self.cache_cfg is not None
                    or self.drop_request or self._side_due())

    def _fill_ahead(self):
        """While the playhead rests: draw the frames after it that are not kept yet (inside the time selection when
        there is one, from its start again after its end), as long as they fit in the RAM preview and in what the system
        has left without dropping any it keeps (short of memory, it halved what was kept and drew on: the kept frames
        walked off forward, the ones behind dropped); anything else asked for stops it at once, and so does the user
        at the mouse or the keys (it goes on once they rest)."""
        if not self.fill_pending or self._input_going() or self.frozen():
            self.fill_pending = self.fill_pending and not self.frozen()      # (unlocking asks again)
            return
        if not (self.cache_on and self.cache_idle) or self.view is None or self.length <= 0 or self.view.get("typing"):
            self.fill_pending = False                    # (words being typed: every key and blink of the caret would start it over)
            return
        w, h, margin, region = self._geometry()
        key = self._cache_key(w, h, margin, region)
        if key is None:
            self.fill_pending = False
            return
        step = self.step()
        lo, hi = (self.loop[0], self.loop[1] + 1) if self.loop else (0, self.length)
        here = min(max(self.pos, lo), hi - 1)
        order = list(range(here, hi, step))
        if self.loop:
            order += range(here - (here - lo) // step * step, here, step)
        asked, self.asked = self.asked, []                  # (the video pictures the frame shown asked for stay what is streamed ahead)
        try:
            for i, p in enumerate(order):
                if self._busy() or self._input_going() or self.frozen():
                    return                                   # (still pending: on from here when it rests again)
                if self.cache.has(p, key):
                    continue
                if not self.cache.room_for(w * h * 4) or self._low_memory(w * h * 4):
                    break                                    # (what the system has left too: never drop kept frames to draw ahead)
                self.filling = (p, i, len(order))
                got = self.store.get(p, key, self.cache._span(p)) if self._stored() else None
                if got is not None:
                    self.cache.put(p, key, got)
                    self._send_bar()
                    continue
                self.readers.next_frame()
                self.holed = False
                with gpu.ui_lock:
                    began = time.monotonic()
                    img = self.renderer.render(self.view, p, w, h, margin=margin) if margin else self.renderer.render(self.view, p, w, h)
                    took = time.monotonic() - began
                img.setText("margin", repr(margin))
                img.setText("took", repr(took))
                if self.holed or self.renderer.errors:
                    img.setText("holed", "1")
                self.renderer.errors.clear()                 # (they show when the frame itself is shown)
                self.cache.put(p, key, img)                  # (no halving when memory runs short: drawing ahead stops above)
                if self._stored():
                    self._write(p, key, img)
                self._send_bar()
        finally:
            self.asked = asked
            self.filling = None
        self.fill_pending = False
        self._send_bar(force=True)

    def _show_still(self, sharp=False):
        """The picture where the playhead stopped. On a tablet (PLAY_SCALES) the pictures of a drag - asked for one
        after the other while the playhead, a clip or a number is dragged - are drawn smaller when one at its size
        is slow, and the last of them again at its size (sharp) once the drag rests."""
        began = time.monotonic()
        self.rough = (not sharp and len(PLAY_SCALES) > 1 and not self.quality and began - self.last_still < SCRUB_S
                      and self.still_took > ROUGH_OVER_S)
        self.dragging = (not sharp and began - self.last_still < SCRUB_S
                         and abs(self.pos - self.last_still_pos) > SCRUB_STEP)       # (a frame or two: ←/→ held - the frame itself)
        self.last_still, self.last_still_pos = began, self.pos
        self.approx, self.in_still = False, True
        try:
            self._show(self.pos)
        finally:
            self.in_still = False
        if not self.rough and not self.approx:
            self.still_took = time.monotonic() - began

    def _next(self, f, n=1):
        """The frame n after f, looping inside the time selection."""
        for _ in range(n):
            f += 1
            if self.loop and f > self.loop[1] and f - 1 <= self.loop[1]:
                f = self.loop[0]
        return f

    def _play_fps(self):
        v = self.view or {}
        return min(v.get("fps", 30.0), v.get("play_fps") or v.get("fps", 30.0))

    def step(self):
        """Frames (of view["fps"]) per picture shown while playing."""
        return max(1, round(self.view["fps"] / self._play_fps()))

    def heard_frame(self, now=None):
        """The frame (and fraction of one) whose sound is heard now, counted on from the picture the clock last
        gave - for the sound displays, which move more often than pictures come. None while not playing. Any
        thread."""
        clock = self.heard
        if not self.playing or clock is None:
            return None
        due, pos, per_s, most = clock
        passed = min(max((time.monotonic() if now is None else now) - due, 0.0), most)     # (never past the sound that is made already)
        at = pos + passed * per_s
        loop = self.loop
        if loop and pos <= loop[1] and at >= loop[1] + 1:
            at = loop[0] + (at - loop[1] - 1) % (loop[1] + 1 - loop[0])
        return at

    def _interrupted(self):
        """Whether what is being played is over: a jump, a stop, another sound device or speed. A new view is
        not that: while a value is dragged one comes with every mouse move, and giving the picture and the sound
        up for each froze both."""
        return bool(self.want is not None or not self.playing or self.quit or self.new_output or self.new_rate)

    def _lead(self):
        """Frames of sound kept queued ahead of the clock: LEAD pictures, or what two pictures take to draw when that
        is more (the output must not run empty while a slow picture is drawn), as far as the output's buffer goes."""
        fps, step = self.view["fps"] * self.rate, self.step()
        lead = max(LEAD * step, math.ceil(2 * self.took * fps / step) * step)
        if self.sink_bytes:
            room = int(self.sink_bytes * fps / (RATE * CHANNELS * 2))      # frames of sound the buffer holds
            lead = min(lead, max(step, room - 2 * step))
        return lead

    def _follow_sound(self, sink):
        """The clock follows the sound. What is heard now is what was queued less what the output still holds; when
        that is behind the clock (the output ran empty while a picture was drawn, or took a moment to start) the
        clock is put back to it. Left alone, the sound stayed that late for good: the output was then full whenever
        more was due, each picture waited for room in it, and the pictures came slower and slower (2 a second)."""
        if sink is None or not self.sink_bytes:
            return
        fps = self.view["fps"] * self.rate
        held = max(0, self.sink_bytes - sink.bytesFree()) + len(self.pending)
        heard = self.audio_n - held * fps / (RATE * CHANNELS * 2)          # frames since playing began
        late = time.monotonic() - self.t0 - heard / fps
        if late > LATE_S:
            self.t0 += late

    def _feed(self, out, sink):
        """Queue the sound up to _lead() frames ahead of the clock, as far as the output has room: what it has no
        room for waits for the next time (self.pending). Nothing waits for the output here - the pictures wait for
        the clock, and the clock follows the sound (_follow_sound)."""
        fps, step = self.view["fps"], self.step()
        if self.audio_f is None:
            self.audio_f = self.pos
        ahead = max(self.shown_n, int((time.monotonic() - self.t0) * fps * self.rate)) + self._lead()
        while not self._interrupted():                      # (react to seeks at once)
            if self.pending:
                free = sink.bytesFree()
                n = out.write(bytes(self.pending[:free])) if free > 0 else 0
                self.pending = self.pending[max(0, n):]
                if n <= 0 or self.pending:
                    return
            if self.audio_n > ahead or self.audio_f >= self.length:
                return
            alone = self.alone
            pcm = self.mixer.mix(self.audio_f / step, fps / step) if alone is None \
                else alone_pcm(alone, self.audio_f / step, fps / step)  # one picture's sound
            a = np.frombuffer(pcm, np.int16).reshape(-1, CHANNELS)
            if len(a):
                peak = np.abs(a.astype(np.int32)).max(axis=0) / 32768.0
                self.peaks[self.audio_n] = (float(peak[0]), float(peak[-1]))
            if self.volume != 1.0:
                pcm = np.clip(a.astype(np.float32) * self.volume, -32768, 32767).astype(np.int16).tobytes()
            if self.keep_pitch and self.rate != 1.0:
                if self.stretcher is None:
                    self.stretcher = stretch.Stretch(self.rate, CHANNELS)
                pcm, self.rate_carry = self.stretcher.feed(pcm, self.rate_carry)
            else:
                pcm, self.rate_carry = speed_pcm(pcm, self.rate, self.rate_carry)
            if out is not None:
                self.pending = memoryview(pcm)
            self.audio_f = self._next(self.audio_f, step)
            self.audio_n += step

    def _play_one(self, out, sink):
        """One picture, on time: the sound is queued first and the pictures follow the clock
        that started with it (a picture that is late is skipped, not shown late)."""
        fps, step = self.view["fps"] * self.rate, self.step()      # (frames per second of the clock)
        self._follow_sound(sink)
        self._feed(out, sink)
        due = self.t0 + self.shown_n / fps
        while not self._interrupted():
            wait = due - time.monotonic()
            if wait <= 0:
                break
            if self.new_view:                               # (time yet: take it in first, the picture has it then)
                return
            time.sleep(min(wait, 0.004))
        if self._interrupted():
            return
        behind = int((time.monotonic() - due) * fps) // step         # pictures
        for _ in range(behind if behind >= 2 else 0):
            self.pos = self._next(self.pos, step)
            self.shown_n += step
        last = self.pos >= self.length - 1
        self.pos = min(self.pos, self.length - 1)
        self.heard = (self.t0 + self.shown_n / fps, self.pos, fps, min(HEARD_AHEAD_S, self._lead() / fps))
        began = time.monotonic()
        self._show(self.pos)
        took = time.monotonic() - began
        if self.frozen():
            self._restart_fps()                             # (none shown: there is no rate to tell of)
        else:
            self.took = took if not self.took else 0.7 * self.took + 0.3 * took
            self._count_fps(began + took)
        if len(PLAY_SCALES) > 1:                            # (pictures that cannot keep up are drawn smaller, and at their size again once they could)
            each = step / fps                               # seconds a picture is shown
            if self.took > 1.2 * each:
                self.play_scale = PLAY_SCALES[-1]
            elif self.took < 0.4 * each:
                self.play_scale = PLAY_SCALES[0]
        for k in [k for k in self.peaks if k < self.shown_n]:
            del self.peaks[k]
        lv = self.peaks.pop(self.shown_n, None)
        if lv:
            self.levels.emit(*lv)
        self.shown_n += step
        if last:
            with self.cv:
                self.playing = False
            return
        self.pos = self._next(self.pos, step)
        if self.pos >= self.length:
            self.pos = self.length - 1
            with self.cv:
                self.playing = False


class Player(QObject):
    """UI-side handle; signals arrive on the UI thread."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thread = QThread()
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.devices = QMediaDevices(self)                 # (its signals come on this, the UI, thread)
        self.devices.audioOutputsChanged.connect(self.worker.outputs_changed, Qt.DirectConnection)
        self.thread.start()

    def stop(self):
        """The program ends: the thread is told to (thread.isRunning() says whether it has)."""
        self.worker.stop()
        self.thread.quit()

    def shutdown(self):
        more = self.worker.side_pending()
        self.stop()
        self.thread.wait(60000 if more else 5000)
