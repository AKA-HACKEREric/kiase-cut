"""What a KiaseLive source shows: a scene (timeline, compound or component) of a KiaseCut project, drawn on a transparent background,
and read again on a thread of its own each time the project's file changes (the editor writes it after every edit)."""
import json
import os
import pickle
import shutil
import re
import tempfile
import threading
import time

import numpy as np
from PySide6.QtGui import QTransform

from kiasecut import edit, glrender, gpu, gpusync, layoutrun, livepicture, pathfollow, project, rack, render, renderexport, soundmeter, stillspans, textnodes, textvars, thumbnail
from kiasecut.cli import load

from . import follow, pace, wire

US = 1_000_000


class ShowError(Exception):
    pass


def names(proj):
    """The names a source can ask for: every component and compound."""
    return [c.get("name") or k for k, c in proj["compounds"].items() if not c.get("fit")]


ENDLESS_US = 30 * 86400 * US              # (longer than OBS runs)


def view_of(proj, name, fps):
    """The project-like view that draws compound `name` (or the one with that id; "": the open timeline) at fps frames a second.
    A component or compound is shown through a clip, as in a timeline, so its parameters' expressions run."""
    comps = proj["compounds"]
    if not name:
        kid = proj["active_timeline"]
        comp = comps[kid]
    else:
        found = [name] if name in comps else [k for k, c in comps.items() if c.get("name") == name]
        if len(found) != 1:
            raise ShowError(("有不只一個叫" if found else "沒有") + f"「{name}」。可以選：" + "、".join(names(proj)))
        kid, comp = found[0], comps[found[0]]
        w, h = comp.get("width") or proj["width"], comp.get("height") or proj["height"]
        level = {"tracks": [], "width": w, "height": h}
        clip = edit.place_compound(proj, level, kid, None, 0)
        clip["id"] = "live"                # (the same at every reading: what is kept by clip stays)
        if comp.get("static"):             # 讀取時間: what is in it that reads the time (LFOs, effects) moves, and goes on without an end
            clip.update(static_live=True, duration_us=ENDLESS_US)
        comp = level
    view = thumbnail.compound_view(proj, comp)
    view["editing"] = False
    view["fps"] = view["play_fps"] = fps
    pathfollow.resolve(view)
    return view


STILL_FRAMES = 1000


def is_still(view, apart=()):
    """Whether nothing in a view whose clips never end moves (apart: but the words of these texts, clock_texts)."""
    return stillspans.frame_spans(view, STILL_FRAMES, apart=[c["id"] for c in apart]) == [(0, STILL_FRAMES)]


def clock_texts(tracks):
    """The texts of a scene's layers (its groups' too) that show a time that runs by itself, but for those an effect shows at other
    moments than now: with nothing else moving, the scene is drawn again only when their words change."""
    out = []
    for t in tracks:
        for c in t["clips"]:
            if any(e.get("filter") in project.PLACE_FILTERS for e in c.get("effects") or ()) or project.frozen(c) is not None:
                continue
            if project.is_group(c):
                out += clock_texts(c["tracks"])
            elif textvars.runs(c.get("text")):
                out.append(c)
    return out


def words(texts, t_us, fps):
    """What texts say at t_us."""
    return tuple(textvars.clip_spec(c, t_us - c["start_us"], (), fps)["content"] for c in texts)


def clock_fps(texts):
    """How often a view where only the words of these texts change has to be looked at: 10 times a second, or as often as it can when one
    shows parts of a second."""
    shapes = [v.get("format") or "" for c in texts for v in textvars.variables(c["text"])]
    shapes += [m[1] or "" for c in texts for m in textvars.REF.findall(c["text"].get("content", ""))]
    if any(textnodes.is_on(c["text"]) for c in texts):       # (文字節點 may write the time any way)
        return None
    return None if any(re.search("S|ff", s) for s in shapes) else 10.0


class SeenAt:
    """The computer's clock at the moment a frame is seen. Worked out from when it was asked for, then kept with the frames' own even
    time (a program is woken a little late now and then: seconds would jump back and forth), until the two differ by SLACK_S."""
    SLACK_S = 0.1

    def __init__(self, fps):
        self.fps, self.base = fps, None

    def __call__(self, frame, want):
        """want: the frame the plugin asks for now, LEAD frames before it is seen."""
        base = time.time() + (wire.LEAD - want) / self.fps
        if self.base is None or abs(base - self.base) > self.SLACK_S:
            self.base = base
        return self.base + frame / self.fps


POLL_S = 0.1                               # how often the project's file is looked at


class Content:
    """One reading of the project: the view drawn, how long it is, where it goes in the picture (fitted into it, whole)."""

    def __init__(self, proj, request, width, height, fps, cache):
        self.view = view_of(proj, request.get("compound") or "", fps)
        self.level = (self.view["tracks"][0]["clips"] or [{}])[0].get("compound_id") if self.view["tracks"] else None      # (the scene's id)
        self.endless = self.view["duration_us"] >= ENDLESS_US
        self.obs = livepicture.asked(self.view["tracks"], self.view.get("compounds"))        # (the sources of OBS it shows)
        self.frames = max(1, round(self.view["duration_us"] / US * fps))
        # nothing in it moves, but for times shown as words: it is drawn when those change, and that picture handed over until then
        shown = self.view["tracks"][0]["clips"][0] if self.endless else {}
        self.clocks = clock_texts((shown.get("compound") or {}).get("tracks") or ())
        self.still = self.endless and is_still(self.view, self.clocks)
        self.picture = self.said = None
        k = min(width / self.view["width"], height / self.view["height"])
        self.w, self.h = max(1, round(self.view["width"] * k)), max(1, round(self.view["height"] * k))
        self.at = ((width - self.w) // 2, (height - self.h) // 2)
        self.whole = (self.w, self.h) == (width, height)
        if not self.endless and soundmeter.wanted(self.view):
            soundmeter.require(self.view, cache, allow_errors=True)


class Show:
    """Draws frame after frame of a scene into a picture width x height; nothing (transparent) while there is none to draw."""

    def __init__(self, request, width, height, fps, feeds=None):
        """feeds: OBS's own sources, for the scenes that show some (feeds.Reader; livepicture.source reads it)."""
        self.request, self.size, self.fps, self.feeds = request, (width, height), fps, feeds
        self.loop = bool(request.get("loop", True))
        self.free = {}                     # (w, h) -> [GPU buffer for the way back, not in use]
        self.cache = tempfile.mkdtemp(prefix="kiaselive-")
        self.video = renderexport._Video(fps, width, height)
        self.renderer = glrender.make(self.video) if gpu.enabled else render.Renderer(self.video)
        self.renderer.cache_dir = self.cache
        self.content = self.waiting = None               # drawn now; read, and drawn from the next frame on
        self.swap = threading.Lock()                     # (waiting: put there by one thread, taken by another)
        self.trouble = ""                                # why the newest reading failed (what was there before stays)
        self.readings = 0
        self._seen = None
        self._read = None                                # the project as it was read (pickled: each change is put over a copy)
        self.said = follow.NOTHING                       # what the editor says it is changing (follow.py)
        self.over = []                                   # ... that of it which is put over the reading
        self.editing = None                              # ... and what it draws over the picture (follow.Editing)
        self._edited = None                              # (what that was made from)
        self._news = threading.Event()
        self._listener = self._reports = None
        self.counts = lambda: None                       # (the newest frame wanted, how many were drawn, wire's air): what pace.py tells the editor
        self._stop = threading.Event()
        self.look()

    # -- the project's file --------------------------------------------------------------------------------
    def _stamp(self):
        try:
            st = os.stat(self.request.get("project") or "")
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def look(self):
        """Read the project when its file is not as it was. Whether it was read."""
        stamp = self._stamp()
        if stamp == self._seen and (stamp or self.trouble):
            return False
        self._seen = stamp
        try:
            if stamp is None:
                raise ShowError(f"還沒有這個專案檔：{self.request.get('project')}")
            self._read = pickle.dumps(load(self.request["project"]), pickle.HIGHEST_PROTOCOL)
            self._make(self.said, follow.fresh(self.said["changes"], stamp[0]))
        except Exception as exc:
            self.trouble = str(exc) or type(exc).__name__
        self.readings += 1
        return True

    def _overlay(self, said):
        """The Editing of what the editor said: the same one while it stays."""
        if said["editing"] == self._edited:
            return self.editing
        return follow.Editing(said["editing"]) if said["editing"] else None

    def _make(self, said, over):
        """The content of the last reading with `over` put over it, to be drawn from the next frame on, and what goes over the picture."""
        proj = pickle.loads(self._read)
        follow.put_over(proj, over)
        made = Content(proj, self.request, *self.size, self.fps, self.cache)
        made.view["laying"] = bool(over)   # (自動排版 follows what is being changed, as in the editor: layoutrun.forcing)
        if self.feeds is not None:         # (asked for already, so that they are there when it is drawn)
            self.feeds.want(made.obs)
        editing = self._overlay(said)
        with self.swap:                    # (together: a frame is never beside what it is round)
            self.waiting, self.editing = made, editing
        self._edited, self.over, self.trouble = said["editing"], over, ""

    def relay(self):
        """Show what the editor says is being changed, when it is something else than what shows. Whether it was."""
        if self._read is None or not self._seen:
            return False
        said = self.said
        over = follow.fresh(said["changes"], self._seen[0])
        try:
            if over == self.over:
                if said["editing"] == self._edited:
                    return False
                self.editing, self._edited = self._overlay(said), said["editing"]
            else:
                self._make(said, over)
        except Exception as exc:
            self.over = over               # (not again for the same)
            self.trouble = str(exc) or type(exc).__name__
        return True

    def hear(self, said):
        self.said = said
        self._news.set()

    def ask(self, request):
        """Show something else: what is there stays until it has been read (by the next look)."""
        self.request, self._seen = request, ()

    def follow(self):
        """Keep looking, and listening to the editor, on threads of their own, until close()."""
        def run():
            while not self._stop.is_set():
                self._news.wait(POLL_S)
                self._news.clear()
                if not self.look():
                    self.relay()
        self._listener = follow.Listener(lambda: self.request.get("project"), self.hear)
        self._reports = pace.Reports(lambda: self.request.get("project"), lambda: self.counts(), lambda: self._listener.paced)
        threading.Thread(target=run, name="project", daemon=True).start()

    # -- drawing -------------------------------------------------------------------------------------------
    def card(self):
        gl = getattr(self.renderer, "gl", None)
        return gl.ctx.info.get("GL_RENDERER", "?") if gl else "CPU"

    def frame_at(self, n):
        """The content's frame n frames after its start."""
        frames = self.content.frames if self.content else 1
        return n % frames if self.loop else max(0, min(n, frames - 1))

    def start(self, n, seen=None):
        """Ask the GPU for the picture n frames after the content's start, without waiting for it: a ticket for finish(). Many may be
        under way: with a game filling the GPU each wait lasts until its frame is done, so a picture is waited for once, not twice.
        seen: the computer's clock when it is seen (SeenAt; None: now)."""
        with textvars.clock_at(textvars.now() if seen is None else seen), textvars.rate_at(self.fps):
            return self._start(n)

    def _start(self, n):
        with self.swap:
            if self.waiting is not None:
                self.content, self.waiting = self.waiting, None
            c, editing = self.content, self.editing
        if c is None:
            return None, None, None, None
        over = (editing, *c.at, c.w, c.h) if editing is not None and editing.level == c.level else None
        frame, r, view = self.frame_at(n), self.renderer, c.view
        said = words(c.clocks, frame / self.fps * US, self.fps) if c.still else None
        if c.picture is not None and said == c.said:
            return None, c.picture, None, over
        self.video.readers.next_frame()
        if not isinstance(r, glrender.GLRenderer):
            return c, r.render(view, frame, c.w, c.h, alpha=True), said, over
        gl = r.gl                          # (GLRenderer.render with alpha, but for how the picture is read back)
        r.root = view
        with layoutrun.drawing(view), gl.ctx:
            gl.new_frame()
            r.drop_frame_mattes()
            r.graph_cache.frame()
            tgt = gl.layer(c.w, c.h, (0.0, 0.0, 0.0, 0.0))
            r.begin(view)
            r.names = rack.values(view, frame / view["fps"] * US)
            try:
                r.gl_tracks(tgt, QTransform.fromScale(c.w / view["width"], c.h / view["height"]), view["tracks"],
                            view["width"], view["height"], view["fps"], frame / view["fps"] * US, c.w / view["width"], view.get("camera"))
                pool = self.free.setdefault((c.w, c.h), [])
                back = pool.pop() if pool else gl.ctx.buffer(reserve=c.w * c.h * 4)
                tgt.fbo.read_into(back, components=4, alignment=1)
                gpusync.flush(gl.ctx)
            finally:
                gl.release(tgt)
                r.drop_frame_mattes()
                gl.end_frame()
        return c, back, said, over

    def finish(self, ticket, out):
        """Wait for a picture and write it to out (a buffer of the whole size): premultiplied RGBA, top row first."""
        c, back, said, over = ticket
        if c is None:                      # (nothing to show, or a picture there was already)
            np.frombuffer(out, np.uint8)[:] = 0 if back is None else back
        else:
            self._take(c, back, out)
            if c.still and not self.renderer.errors:
                c.picture, c.said = np.frombuffer(out, np.uint8).copy(), said
        if over is not None:               # (last: what is kept is the picture alone)
            over[0].draw(out, *self.size, *over[1:])

    def _take(self, c, back, out):
        W, H = self.size
        if isinstance(self.renderer, glrender.GLRenderer):
            with self.renderer.gl.ctx:     # (left after start(): on Linux no context is current then, and there is no buffer to be read)
                if c.whole:
                    back.read_into(out)
                    part = None
                else:
                    part = np.frombuffer(back.read(), np.uint8).reshape(c.h, c.w, 4)
            self.free[(c.w, c.h)].append(back)
            if part is None:
                return
        else:
            part = np.frombuffer(back.constBits(), np.uint8).reshape(c.h, back.bytesPerLine())[:, :c.w * 4].reshape(c.h, c.w, 4)
        a = np.frombuffer(out, np.uint8).reshape(H, W, 4)
        a[:] = 0
        a[c.at[1]:c.at[1] + c.h, c.at[0]:c.at[0] + c.w] = part

    def draw(self, n, seen=None):
        """The picture n frames after the start, at once: an array (height, width, 4)."""
        a = np.empty((self.size[1], self.size[0], 4), np.uint8)
        self.finish(self.start(n, seen), a)
        return a

    def warm(self, steps=24):
        """Draw some moments of the content once, so that shaders, fonts and pictures are ready before it is live."""
        self.draw(0)
        frames = self.content.frames if self.content else 1
        if self.content and self.content.endless:        # (its first seconds)
            frames = round(steps / 4 * self.fps)
        for i in range(min(steps, frames)):
            self.draw(frames * i // steps)
        for t in [self.start(0) for _ in range(3)]:          # (and the buffers of as many as are under way at once)
            self.finish(t, np.empty(self.size[0] * self.size[1] * 4, np.uint8))

    def errors(self):
        return sorted(set(self.renderer.errors))

    def close(self):
        self._stop.set()
        self._news.set()
        if self._listener is not None:
            self._listener.close()
            self._reports.close()
        self.video.close()
        self.renderer.close()
        shutil.rmtree(self.cache, ignore_errors=True)


def parse(request):
    """The plugin's request (JSON bytes) as a dict."""
    r = json.loads(request.decode("utf-8") or "{}")
    if not isinstance(r, dict):
        raise ShowError("看不懂插件的要求")
    return r
