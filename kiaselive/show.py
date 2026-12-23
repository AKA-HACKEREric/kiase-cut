"""What a KiaseLive source shows: a scene (timeline, compound or component) of a KiaseCut project, drawn on a transparent background,
and read again on a thread of its own each time the project's file changes (the editor writes it after every edit)."""
import json
import os
import shutil
import tempfile
import threading

import numpy as np
from PySide6.QtGui import QTransform

from kiasecut import edit, glrender, gpu, gpusync, pathfollow, project, rack, render, renderexport, soundmeter, stillspans, thumbnail
from kiasecut.cli import load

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
        if comp.get("static"):             # 讀取時間: what is in it that reads the time (LFOs, effects) moves, and goes on without an end
            clip.update(static_live=True, duration_us=ENDLESS_US)
        comp = level
    view = thumbnail.compound_view(proj, comp)
    view["editing"] = False
    view["fps"] = view["play_fps"] = fps
    pathfollow.resolve(view)
    return view


STILL_FRAMES = 1000


def is_still(view):
    """Whether nothing in a view whose clips never end moves."""
    return stillspans.frame_spans(view, STILL_FRAMES) == [(0, STILL_FRAMES)]


POLL_S = 0.1                               # how often the project's file is looked at


class Content:
    """One reading of the project: the view drawn, how long it is, where it goes in the picture (fitted into it, whole)."""

    def __init__(self, request, width, height, fps, cache):
        self.view = view_of(load(request["project"]), request.get("compound") or "", fps)
        self.endless = self.view["duration_us"] >= ENDLESS_US
        self.frames = max(1, round(self.view["duration_us"] / US * fps))
        # nothing in it moves: it is drawn once, and that picture handed over from then on
        self.still = self.endless and is_still(self.view)
        self.picture = None
        k = min(width / self.view["width"], height / self.view["height"])
        self.w, self.h = max(1, round(self.view["width"] * k)), max(1, round(self.view["height"] * k))
        self.at = ((width - self.w) // 2, (height - self.h) // 2)
        self.whole = (self.w, self.h) == (width, height)
        if not self.endless and soundmeter.wanted(self.view):
            soundmeter.require(self.view, cache, allow_errors=True)


class Show:
    """Draws frame after frame of a scene into a picture width x height; nothing (transparent) while there is none to draw."""

    def __init__(self, request, width, height, fps):
        self.request, self.size, self.fps = request, (width, height), fps
        self.loop = bool(request.get("loop", True))
        self.free = {}                     # (w, h) -> [GPU buffer for the way back, not in use]
        self.cache = tempfile.mkdtemp(prefix="kiaselive-")
        self.video = renderexport._Video(fps, width, height)
        self.renderer = glrender.make(self.video) if gpu.enabled else render.Renderer(self.video)
        self.renderer.cache_dir = self.cache
        self.content = self.waiting = None               # drawn now; read, and drawn from the next frame on
        self.trouble = ""                                # why the newest reading failed (what was there before stays)
        self.readings = 0
        self._seen = None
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
            self.waiting = Content(self.request, *self.size, self.fps, self.cache)
            self.trouble = ""
        except Exception as exc:
            self.trouble = str(exc) or type(exc).__name__
        self.readings += 1
        return True

    def ask(self, request):
        """Show something else: what is there stays until it has been read (by the next look)."""
        self.request, self._seen = request, ()

    def follow(self):
        """Keep looking, on a thread of its own, until close()."""
        def run():
            while not self._stop.wait(POLL_S):
                self.look()
        threading.Thread(target=run, name="project", daemon=True).start()

    # -- drawing -------------------------------------------------------------------------------------------
    def card(self):
        gl = getattr(self.renderer, "gl", None)
        return gl.ctx.info.get("GL_RENDERER", "?") if gl else "CPU"

    def frame_at(self, n):
        """The content's frame n frames after its start."""
        frames = self.content.frames if self.content else 1
        return n % frames if self.loop else max(0, min(n, frames - 1))

    def start(self, n):
        """Ask the GPU for the picture n frames after the content's start, without waiting for it: a ticket for finish(). Many may be
        under way: with a game filling the GPU each wait lasts until its frame is done, so a picture is waited for once, not twice."""
        if self.waiting is not None:
            self.content, self.waiting = self.waiting, None
        c = self.content
        if c is None:
            return None, None
        if c.picture is not None:
            return c, None
        self.video.readers.next_frame()
        frame, r, view = self.frame_at(n), self.renderer, c.view
        if not isinstance(r, glrender.GLRenderer):
            return c, r.render(view, frame, c.w, c.h, alpha=True)
        gl = r.gl                          # (GLRenderer.render with alpha, but for how the picture is read back)
        r.root = view
        with gl.ctx:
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
        return c, back

    def finish(self, ticket, out):
        """Wait for a picture and write it to out (a buffer of the whole size): premultiplied RGBA, top row first."""
        c, back = ticket
        if c is None:
            np.frombuffer(out, np.uint8)[:] = 0
            return
        if back is None:
            np.frombuffer(out, np.uint8)[:] = c.picture
            return
        self._take(c, back, out)
        if c.still and not self.renderer.errors:
            c.picture = np.frombuffer(out, np.uint8).copy()

    def _take(self, c, back, out):
        W, H = self.size
        if isinstance(self.renderer, glrender.GLRenderer):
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

    def draw(self, n):
        """The picture n frames after the start, at once: an array (height, width, 4)."""
        a = np.empty((self.size[1], self.size[0], 4), np.uint8)
        self.finish(self.start(n), a)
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
        self.video.close()
        self.renderer.close()
        shutil.rmtree(self.cache, ignore_errors=True)


def parse(request):
    """The plugin's request (JSON bytes) as a dict."""
    r = json.loads(request.decode("utf-8") or "{}")
    if not isinstance(r, dict):
        raise ShowError("看不懂插件的要求")
    return r
