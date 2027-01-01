"""The canvas interaction layer (畫布互動層): what an app needs round a Preview (ui/preview.py) to edit on it, without
KiaseCut's window.

The Preview itself already does the interaction - Figma-style picking and entering groups, transform handles, editing
through transformed groups and path booleans (the geometry in kiasecut/canvasgeo.py: Box, lift / unlift, Box.cxf()),
the pen (ui/pentool.py), a shape's own handles (ui/shapehandles.py), snapping, align and space - and says what was done
with signals. What it needed from KiaseCut's MainWindow, and what is here instead:

- `FrameSource`: what draws the pictures the Preview shows (it draws none of its own). It follows the Preview's
  renderWidth and pushes pictures with show_image(). KiaseCut's is its Player (ui/player.py, a worker thread drawing
  MainWindow.snapshot(), with MainWindow.on_frame / on_texture / set_render_width) and stays as it is.
  `StaticFrameSource` draws a view with the core's CPU renderer, synchronously - a static design app's.
- `Tools`: the tool in use (select, a shape, the pen, the hand, zoom, text) for the Preview shown, which tool strip
  or card shows it, and the way back to select when a shape / a path is done. KiaseCut's ToolStrip and MainWindow keep
  their own (unchanged); KiaseDesign's ToolCard follows this one.
- `Navigation`: the hand, the zoom tool, the text tool's click, space / right-button panning and 滾輪縮放 over the
  Preview's own wheel (which follows the user's 按鍵行為), as Lunacy / Figma move round a canvas.
- `SessionCanvas`: a Preview kept in step with an editing session (kiasecut/session.py): the scene and the selection
  from it, picks, drags and typed words back to it as edits.

The Preview's view itself has public calls now (zoom_percent / set_zoom_percent / centre_on / fit_canvas_rect /
canvas_rect / to_canvas, and `surround`, the colour round the canvas, its own).
"""
import io
import math
import pickle
import time

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter

from .. import camera, edit, fonts, fx, gpu, grouppivot, lights, project, render

MARGIN = 0.25            # how much of what lies round the canvas a StaticFrameSource draws (a fraction of it on every side)
WHOLE_PX = 4096          # the widest the whole canvas is drawn; a sharp source draws only what the screen shows past it
PART_SHARE = 0.5         # (sharp) ... and below it too, when that is less than this much of the whole (by area): cheaper
PART_PAD = 64            # (sharp) device px drawn round what the screen shows: a small pan needs no picture at once
AIM_MS = 40              # (sharp) a glide's resting place is drawn for once it has stayed the same this long
AIM_PX = 3               # (sharp) a glide's resting place this far from the one a picture was drawn for: another picture
BUSY_MS = 15             # a picture that cannot be drawn now (another thread is drawing) is tried again this much later
MOVE_SHARE = 0.8         # (sharp) ... and while it still moves, once the part drawn covers less than this much of the view,
MOVE_MS = 30             # ... at most this often
MOVE_DRAW_S = 0.02       # ... and only while the last picture took no longer than this to draw
MOVE_SLOW_MS = 250       # ... (slower: only this often)
SETTLE_MS = 60           # (sharp) a part is drawn once the zoom / pan rests this long; the last picture, moved and scaled, till then
BACK_PX = 1024           # (sharp) the width of the whole picture shown under the part (what a pan or a zoom out uncovers)
BACK_MS = 300            # ... drawn this long after the content last changed


class FrameSource(QObject):
    """Draws the pictures one Preview shows: at the width the Preview asks for (renderWidth), again on request().
    A subclass gives picture(width) -> QImage (with its "margin" text: how much round the canvas it holds).

    sharp (a design app's, as Lunacy / Figma stay sharp however far they zoom in): past WHOLE_PX, only the part of the
    canvas the screen shows (and PART_PAD round it) is drawn, at the screen's own device px - picture(width, part):
    part = (left, top, right, bottom) as fractions of the canvas, width / height the canvas's device px (floats) - laid
    on the screen pixel for pixel (its text "screen"); a zoom or a pan draws it again once it rests (SETTLE_MS), the
    last picture moved and scaled till then, and back(width) under it (whole, smaller) where the part does not reach.
    Below WHOLE_PX too when the part is less than PART_SHARE of the whole. A sharp source draws nothing on a zoom step
    itself: only once the view rests (each step: the Preview moving and scaling the picture it has); on a pan, also once
    the part drawn has slid mostly out of sight, where drawing is quick (_region)."""

    def __init__(self, parent=None, sharp=False):
        super().__init__(parent)
        self.preview = None
        self.width = 0                                  # device px the canvas is shown at (renderWidth)
        self.sharp = sharp
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.draw)
        self.settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self.settle.timeout.connect(self.draw)
        self.back_timer = QTimer(self, singleShot=True, interval=BACK_MS)
        self.back_timer.timeout.connect(self._draw_back)
        self.aim = QTimer(self, singleShot=True, interval=AIM_MS)
        self.aim.timeout.connect(self.draw)
        self.drawn_part = None                          # (sharp) the part the picture shown holds, or None (the whole)
        self.drawn_at, self.draw_s = -1e9, 0.0          # when a picture was last drawn (time.monotonic) and how long it took
        self._aimed = None                              # (zoom, pan x, pan y) the view glides to that a picture was asked for (_aim)
        self._width_drawn = None                        # the width (device px of the canvas) the picture shown was drawn at

    def attach(self, preview):
        self.preview = preview
        preview.renderWidth.connect(self._render_width)
        if self.sharp:
            preview.regionChanged.connect(self._region)
            preview.installEventFilter(self)            # (a wheel turning: the view is moving even before it changes - view_moving)
        self.request()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Wheel:
            self.moved_at = time.monotonic()
        return False

    def request(self):
        """Draw again (once the event loop comes round: many requests, one picture)."""
        self.timer.start()

    def _render_width(self, w):
        if w != self.width:
            self.width = w
            self.moved_at = time.monotonic()
            if self.sharp:                              # (a zoom step only moves and scales the last picture)
                self.settle.start()
                self._aim()
            else:
                self.request()

    def _aim(self):
        """(sharp) Whether the view is gliding (a smooth zoom, the inertia of a pan). The picture is then drawn at once for
        where it will rest (Preview.view_target) - once for each place it glides to - and shown scaled into the view
        until it gets there: it was drawn only once the glide had ended and the view had rested."""
        pv = self.preview
        target = pv.view_target() if self.sharp and hasattr(pv, "view_target") else None
        if target is None:
            self._aimed = None
            self.aim.stop()
            return False
        z, pan = target
        was = self._aimed
        if was is None or abs(z / was[0] - 1.0) > 1e-3 or abs(pan.x() - was[1]) > AIM_PX or abs(pan.y() - was[2]) > AIM_PX:
            self._aimed = (z, pan.x(), pan.y())
            self.aim.start()                            # (once it has been the place for AIM_MS: each notch of a wheel still
        return True                                     #  turning moves it - a picture for each made the wheel itself slow)

    def _region(self, _region):
        if self.sharp:                                  # (the part to draw follows the view, once it rests)
            self.moved_at = time.monotonic()
            self.settle.start()
            if self._aim():                             # (gliding: drawn for where it will rest)
                return
            # ... and while it moves too, once the part drawn has slid mostly out of sight (a pan with the wheel showed
            # only the small picture under it, blurred, until the hand rested): as often as drawing leaves half the time
            # to the moving itself.
            # (Only where a picture is quick to draw - MOVE_DRAW_S: a big screen at 2x takes 30 ms and more for one, which
            # made the pan itself jerky - there it waits for the rest, as before;
            # ... tried again every MOVE_SLOW_MS: the last one may have been slow for drawing layers not drawn before.)
            wait = max(MOVE_MS / 1000, 2 * self.draw_s) if self.draw_s <= MOVE_DRAW_S else MOVE_SLOW_MS / 1000
            if self.drawn_part is not None and self.width == self._width_drawn \
                    and self.moved_at - self.drawn_at >= wait and self._in_sight() < MOVE_SHARE:      # (a pan: at the size drawn)
                self.timer.start()

    def _in_sight(self):
        """(sharp) how much of what the screen shows now the part drawn covers (0 - 1)."""
        got = self.part()
        if got is None or self.drawn_part is None:
            return 1.0
        (x0, y0, x1, y1), _w, _h = got
        a0, b0, a1, b1 = self.drawn_part
        return max(0.0, min(x1, a1) - max(x0, a0)) * max(0.0, min(y1, b1) - max(y0, b0)) / max(1e-12, (x1 - x0) * (y1 - y0))

    def view_moving(self, within):
        """Whether the view was zoomed or panned less than `within` ms ago (what can wait does not draw in between)."""
        return time.monotonic() - getattr(self, "moved_at", -1e9) < within / 1000

    def picture(self, width, part=None):
        raise NotImplementedError

    def back(self, width):
        """(sharp) the whole picture at width, shown under a part: picture(width) unless a subclass knows better."""
        return self.picture(width)

    def part(self):
        """(sharp) (part, width, height): what the screen shows of the canvas and PART_PAD round it, as fractions of the
        canvas, its edges on whole device px of the screen, within the margin; None when nothing of it is on the screen."""
        pv = self.preview
        dpr = pv.devicePixelRatioF()
        r = pv.canvas_rect()
        width, height = r.width() * dpr, r.height() * dpr
        ox, oy = r.x() * dpr, r.y() * dpr               # (where the canvas's top left is, device px of the widget)
        m = getattr(self, "margin", 0.0)
        x0 = max(math.floor(-PART_PAD), math.ceil(ox - m * width))
        y0 = max(math.floor(-PART_PAD), math.ceil(oy - m * height))
        x1 = min(math.ceil(pv.width() * dpr + PART_PAD), math.floor(ox + (1 + m) * width))
        y1 = min(math.ceil(pv.height() * dpr + PART_PAD), math.floor(oy + (1 + m) * height))
        if x1 <= x0 or y1 <= y0 or width <= 0 or height <= 0:
            return None
        return ((x0 - ox) / width, (y0 - oy) / height, (x1 - ox) / width, (y1 - oy) / height), width, height

    def draw(self):
        if self.preview is None:
            return
        if not gpu.ui_lock.acquire(blocking=False):     # (another thread is drawing - KiaseDesign's other artboards, up to
            self.timer.start(BUSY_MS)                   #  300 ms each: not waited for here, where nothing else would go on;
            return                                      #  the picture shown stays, moved and scaled, a little longer)
        began = time.monotonic()
        try:
            pv = self.preview
            if self._aimed is not None and hasattr(pv, "at_target"):
                with pv.at_target() as aimed:           # (gliding: the picture of where the view will rest)
                    self._draw(aimed)
            else:
                self._draw()
        finally:
            gpu.ui_lock.release()
            self.timer.setInterval(0)
            self.drawn_at = time.monotonic()
            self.draw_s = self.drawn_at - began

    def _draw(self, aimed=False):
        self.timer.stop()
        if aimed:                                       # (drawn again where it rests - mostly from what is kept by then)
            width = round(self.preview.canvas_rect().width() * self.preview.devicePixelRatioF())
        else:
            self.settle.stop()
            width = self.width or self.preview.width()
        got = self.part() if self.sharp else None
        if got is not None and (width > WHOLE_PX or self._share(got) < PART_SHARE):
            part, w, h = got
            img = self.picture(w, part, h)
            if img is not None:
                if not img.text("screen"):              # (a picture kept and shown again: not copied to say it again)
                    img.setText("screen", "1")
                if self.drawn_part is None or self.preview.backdrop is None:
                    self.back_timer.start(0)            # (just zoomed in this far: something under the part soon)
                else:
                    self.back_timer.start(BACK_MS)      # (start(0) above set the interval: say it again)
                self.drawn_part = part
                self._width_drawn = None if aimed else self.width
                self.preview.show_image(img)
            return
        img = self.picture(max(64, min(WHOLE_PX, width)))
        if img is not None:
            if self.drawn_part is not None:
                self.back_timer.stop()
                self.drawn_part = None
                self.preview.set_backdrop(None)
            self.preview.show_image(img)

    def _share(self, got):
        """How much of the whole picture (the canvas and its margin) a part is, by area."""
        (x0, y0, x1, y1), _w, _h = got
        m = 1 + 2 * getattr(self, "margin", 0.0)
        return (x1 - x0) * (y1 - y0) / (m * m)

    def _draw_back(self):
        if self.preview is not None and self.drawn_part is not None:
            if self.view_moving(SETTLE_MS):                  # (the view is moving - a zoom, a pan: once it rests, not in between)
                self.back_timer.start(BACK_MS)
                return
            if not gpu.ui_lock.acquire(blocking=False):      # (another thread is drawing: later, as draw())
                self.back_timer.start(BACK_MS)
                return
            try:
                self.preview.set_backdrop(self.back(BACK_PX))
            finally:
                gpu.ui_lock.release()


def separable(view, compounds=False):
    """Whether the level's tracks can be drawn apart and laid on each other with the same picture: every layer a picture,
    a shape, a text or a group of them, in the normal blend, working on nothing under it (套用至背景, a filter clip),
    reading no other layer (a 軌道 mask or source node, a visualizer) and no camera, no lights. compounds: a static
    compound clip (a component's instance) whose content is so is one too (KiaseDesign's layer pictures)."""
    if camera.on(view.get("camera")):
        return False

    def ok(tracks):
        for tr in tracks:
            for c in tr["clips"]:
                group = project.is_group(c)
                inner = (c.get("compound") or {}) if compounds and c["type"] == "compound" else None
                if inner is not None and not (inner.get("static") and not camera.on(inner.get("camera")) and ok(inner["tracks"])):
                    return False
                if not group and inner is None and c["type"] not in ("image", "text"):
                    return False
                if c.get("blend", "normal") != "normal" or camera.is_clip(c) or lights.is_clip(c) or c.get("viz") or c.get("obs"):
                    return False
                if project.backdrop_of(c)[0]:
                    return False
                if _refers(c) or (group and not ok(c["tracks"])):
                    return False
        return True
    return ok(view["tracks"])


def _refers(c):
    """Whether clip c reads another layer: a mask, an effect's source or a node effect's source node taken from a track or
    a clip."""
    stack = [c]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if x is not c and "start_us" in x and x.get("type"):      # (a group's own clips: looked at on their own)
                continue
            if "track_id" in x or "clip_id" in x or x.get("kind") == "track":
                return True
            stack.extend(x.values())
        elif isinstance(x, (list, tuple)):
            stack.extend(x)
    return False


class StaticFrameSource(FrameSource):
    """A view drawn at one time with the core's CPU renderer (render.Renderer), synchronously, `margin` round it drawn
    clear (the Preview's surround shows there, not a video's black). view() gives the project-like dict to draw, t_us()
    the time. under(painter, canvas_rect), when given, paints under the picture (a level's own fill, say) and may set a
    clip (what lies outside not drawn); what it paints must come from the view (the picture is drawn again only when the
    view, the width, the time, the fonts or the filters' files change; forget() for anything else)."""

    def __init__(self, view, t_us=lambda: 0, margin=MARGIN, under=None, moving=None, parent=None, sharp=False):
        super().__init__(parent, sharp)
        self.view, self.t_us, self.margin, self.under, self.moving = view, t_us, margin, under, moving
        self.renderer = render.Renderer()
        self._last = None                               # (what the last picture was drawn from, the picture)
        self._parts = {}                                # "below" / "above" -> (what it was drawn from, its picture): split()
        self._back = None                               # (sharp) (what the whole picture under a part was drawn from, it)

    def forget(self):
        """Draw the next picture even if nothing it is drawn from changed (a file it shows changed on disk, say)."""
        self._last = None
        self._parts = {}
        self._back = None

    @staticmethod
    def _key(*what):
        out = io.BytesIO()
        pickler = pickle.Pickler(out, pickle.HIGHEST_PROTOCOL)
        pickler.fast = True                             # (no memo: equal dicts that are other objects pickle the same)
        try:
            pickler.dump(what)
        except (ValueError, RecursionError, pickle.PicklingError, TypeError):
            return None
        return out.getvalue()

    def picture(self, width, part=None, height=None):
        """The picture at width (with part: only that part of the canvas, the canvas height px high); the last one again
        when what it is drawn from has not changed - a pick, a panel opened, a refresh after an edit that changed nothing
        drawn (each drew the whole canvas again: 100 ms for a thousand layers)."""
        v = self.view()
        t = self.t_us()
        geo = (width, part, height) if part else width
        key = self._key(v, geo, t, self.margin, fonts.map_key(), fx.generation)
        if key is not None and self._last is not None and self._last[0] == key:
            return self._last[1]
        ids = self.moving() if self.moving is not None else None
        img = self._split(v, geo, t, ids) if ids else None
        if img is None:
            img = self._render(v, geo, t)
        img = self._finish(img, geo)
        self._last = (key, img) if key is not None else None
        return img

    def back(self, width):
        """(sharp) the whole picture under a part, drawn again only when what it is drawn from changed."""
        v = self.view()
        t = self.t_us()
        key = self._key(v, width, t, self.margin, fonts.map_key(), fx.generation)
        if key is None or self._back is None or self._back[0] != key:
            self._back = (key, self._finish(self._render(v, width, t), width))
        return self._back[1]

    def _render(self, v, geo, t_us):
        """The view drawn at geo: a width, or (width, part, height) - only that part (render.Renderer.sharp)."""
        width, part, height = geo if isinstance(geo, tuple) else (geo, None, None)
        h = height if part else max(36, round(width * v["height"] / v["width"]))
        gpu.ui_lock.acquire()                           # (another thread's drawing - KiaseDesign's other artboards - takes turns)
        was = gpu.enabled
        gpu.enabled = False                             # (the CPU renderer: the frame's GPU path wants a player's context)
        self.renderer.sharp = bool(part)
        self.renderer.square = self.sharp               # (a design app's: a picture's pixels as squares past its own size)
        try:
            if part:
                return self.renderer.render(v, round(t_us * v["fps"] / 1_000_000), width, h, alpha=True, region=part)
            return self.renderer.render(v, round(t_us * v["fps"] / 1_000_000), width, h, alpha=True, margin=self.margin)
        finally:
            gpu.enabled = was
            self.renderer.sharp = self.renderer.square = False
            gpu.ui_lock.release()

    def _split(self, v, geo, t_us, ids):
        """While clips are being dragged (moving(): their ids): the tracks below the ones that hold them and those above
        are drawn once and kept, and only the tracks in between (the dragged clips') are drawn for each mouse move, the
        three laid on each other. None when the level's layers do not stay apart (separable()): drawn whole then.
        (A thousand layers took 100 ms a move.) What it gives can differ by one level of a colour where see-through
        pictures overlap (rounded once more): the picture after the drag is drawn whole."""
        tracks = v["tracks"]
        if not separable(v):
            return None
        held = [i for i, tr in enumerate(tracks)
                if any(k["id"] in ids for c in tr["clips"] for k in project.walk_clips([{"clips": [c]}]))]
        if not held:
            return None
        lo, hi = held[0], held[-1] + 1
        common = self._key(geo, t_us, self.margin, fonts.map_key(), fx.generation, {k: x for k, x in v.items() if k != "tracks"})
        if common is None:
            return None
        out = self._render(dict(v, tracks=tracks[lo:hi]), geo, t_us)
        below = self._part("below", dict(v, tracks=tracks[:lo]), geo, t_us, common) if lo else None
        above = self._part("above", dict(v, tracks=tracks[hi:]), geo, t_us, common) if hi < len(tracks) else None
        p = QPainter(out)                                # (the parts drawn first: nothing can fail while it paints)
        try:
            p.setCompositionMode(QPainter.CompositionMode_DestinationOver)
            if below is not None:
                p.drawImage(0, 0, below)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            if above is not None:
                p.drawImage(0, 0, above)
        finally:
            p.end()
        return out

    def _part(self, name, v, geo, t_us, common):
        key = self._key(v["tracks"], common)
        got = self._parts.get(name)
        if key is not None and got is not None and got[0] == key:
            return got[1]
        img = self._render(v, geo, t_us)
        self._parts[name] = (key, img)
        return img

    def _finish(self, img, geo):
        rect = img.text("rect")
        if self.under is not None:
            out = QImage(img.size(), QImage.Format_ARGB32_Premultiplied)
            out.fill(Qt.transparent)
            p = QPainter(out)
            if isinstance(geo, tuple):                  # (a part: where the canvas is in it)
                width, (x0, y0, _x1, _y1), height = geo
                board = QRectF(-x0 * width, -y0 * height, width, height)
            else:
                k = self.margin / (1 + 2 * self.margin)
                mx, my = img.width() * k, img.height() * k
                board = QRectF(mx, my, img.width() - 2 * mx, img.height() - 2 * my)
            self.under(p, board)
            p.drawImage(0, 0, img)
            p.end()
            img = out
            if rect:
                img.setText("rect", rect)
        img.setText("margin", repr(self.margin))
        return img


class Tools(QObject):
    """The tool in use on the canvas. preview() gives the Preview it works on (an app with tabs: the one in front).
    shapes: {tool: shape preset key} (assets: "shape.rect", ...), the tools that drag out a shape; "pen" draws a path;
    "pencil" draws freehand; "hand", "zoom" and "text" are Navigation's; "select" is the Preview's own. groups: [[tool, ...]] in the order a
    tool's key pressed again goes round them; works(tool) says whether a tool can be used yet."""
    changed = Signal(str)                    # the tool now in use
    CURSORS = {"hand": Qt.OpenHandCursor, "zoom": Qt.CrossCursor, "text": Qt.IBeamCursor}

    def __init__(self, preview, shapes=None, groups=(), works=lambda tool: True, parent=None):
        super().__init__(parent)
        self.preview = preview
        self.shapes = dict(shapes or {})
        self.groups = [list(g) for g in groups]
        self.works = works
        self.tool = "select"
        self._switching = False

    def watch(self, pv):
        """A Preview whose shape tool / pen ending brings the select tool back (and V over it: select)."""
        pv.shapeToolToggled.connect(lambda on: on or self._ended())
        pv.penToggled.connect(lambda on: on or self._ended())
        pv.pencilToggled.connect(lambda on: on or self._ended())
        pv.selectToolRequested.connect(lambda: self.set("select"))

    def next_in_group(self, tool):
        """The tool after `tool` in its group that works (its key pressed again)."""
        g = next((g for g in self.groups if tool in g), [tool])
        i = g.index(tool)
        return next((t for t in g[i + 1:] + g[:i] if self.works(t)), tool)

    def key(self, tool):
        """A tool's key: that tool; pressed again while it is in use, the next one of its group."""
        return self.set(self.next_in_group(tool) if self.tool == tool else tool)

    def set(self, tool):
        """Use tool (a shape being dragged out ends; a path being drawn is kept, as MainWindow.toggle_pen does)."""
        if not self.works(tool):
            return False
        pv = self.preview()
        self._switching = True
        try:
            pv.shape_end()
            pv.pencil_end()
            pv.pen_stop()
            self.tool = tool
            if tool in self.shapes:
                pv.shape_begin(self.shapes[tool])
            elif tool == "pen":
                pv.pen_begin()
            elif tool == "pencil":
                pv.pencil_begin()
        finally:
            self._switching = False
        if tool in self.CURSORS:
            pv.setCursor(self.CURSORS[tool])
        elif tool == "select":
            pv.unsetCursor()
        self.changed.emit(tool)
        return True

    def _ended(self):
        pv = self.preview()
        if not self._switching and pv.shape_tool is None and pv.pen is None and pv.pencil is None and (self.tool in self.shapes or self.tool in ("pen", "pencil")):
            self.tool = "select"
            self.changed.emit("select")


class Navigation(QObject):
    """Lunacy's way round the canvas, over the Preview's own (an event filter on it). The wheel is the Preview's: it
    follows the user's 按鍵行為 set - `wheel_zoom` makes it zoom whatever the set says. Space held (`space`) or the hand
    tool: a left drag pans; `right_pan`: a right drag pans; the zoom tool: a click zooms in (Alt: out); the text tool: a
    click says where (textAt, canvas px)."""
    textAt = Signal(float, float)

    def __init__(self, tools, parent=None):
        super().__init__(parent)
        self.tools = tools
        self.wheel_zoom = False
        self.right_pan = False
        self.space = False
        self._pan_from = None
        self._right_moved = False

    def watch(self, preview):
        preview.installEventFilter(self)

    def panning(self):
        return self.space or self.tools.tool == "hand"

    def eventFilter(self, pv, e):
        t = e.type()
        if t == QEvent.Wheel and self.wheel_zoom:              # (滾輪縮放 on: the wheel zooms, whatever the set says)
            d = e.angleDelta()
            pv.zoom_to(pv.zoom * 1.25 ** ((d.y() or d.x()) / 120), e.position())
            return True
        if t == QEvent.MouseButtonPress:
            b = e.button()
            if (b == Qt.LeftButton and self.panning()) or (b == Qt.RightButton and self.right_pan):
                self._pan_from = e.position()
                self._right_moved = False
                return True
            if b == Qt.LeftButton and self.tools.tool == "zoom":
                pv.zoom_to(pv.zoom * (0.8 if e.modifiers() & Qt.AltModifier else 1.25), e.position())
                return True
            if b == Qt.LeftButton and self.tools.tool == "text":
                self.textAt.emit(*pv.to_canvas(e.position()))
                return True
        if t == QEvent.MouseMove and self._pan_from is not None:
            pv.pan += e.position() - self._pan_from
            self._right_moved = self._right_moved or (e.position() - self._pan_from).manhattanLength() > 2
            self._pan_from = e.position()
            pv.view_changed()
            return True
        if t == QEvent.MouseButtonRelease and self._pan_from is not None:
            self._pan_from = None
            return True
        return False


class SessionCanvas(QObject):
    """A Preview kept in step with an editing session (kiasecut.session.Session): its open level's scene at
    session.frame_us (0 when it has none) with the values being dragged (session.shown_view()), its selection; picks
    select in the session, drags are shown live (session.set_live) and become one edit on release (session.apply), words
    typed on the canvas too. A cut-down MainWindow.on_preview_params / on_preview_moves: no parenting, no batches."""

    def __init__(self, session, preview, source=None, parent=None):
        super().__init__(parent)
        self.session, self.preview, self.source = session, preview, source
        if source is not None:
            source.attach(preview)
        sel = lambda ids, primary=None: session.select(ids, primary) if hasattr(session, "select") else session.selection.set(ids, primary)
        pv = preview
        pv.selectionPicked.connect(lambda ids, primary: sel(ids, primary))
        pv.clipPicked.connect(lambda c: sel({c["id"]} if c else set(), c["id"] if c else None))
        pv.groupPicked.connect(lambda c: sel({c["id"]}, c["id"]) if c else None)
        pv.paramsLive.connect(lambda cid, g, vals: session.set_live((cid, g, vals)))
        pv.movesLive.connect(lambda moves: session.set_live((moves,)))
        pv.dupLive.connect(lambda _moves: session.set_live(None))       # (Alt: the layers stay where they were; no copies here)
        pv.paramsCommitted.connect(self.on_params)
        pv.movesCommitted.connect(self.on_moves)
        pv.textEdited.connect(self.on_text)
        pv.grabCancelled.connect(lambda: session.set_live(None))
        for sig in (("changed",) if hasattr(session, "changed") else ("edited", "levelChanged", "projectChanged")):
            getattr(session, sig).connect(self.refresh)      # (an app's session may say it once for all: changed)
        session.selection.changed.connect(self.refresh)
        if hasattr(session, "liveChanged"):
            session.liveChanged.connect(self.schedule)
        self.refresh()

    def t_us(self):
        return getattr(self.session, "frame_us", 0)

    def refresh(self, *_):
        s, sel = self.session, self.session.selection
        self.preview.set_scene(s.shown_view(self.t_us()), self.t_us(), sel.primary, sel.ids)
        self.schedule()

    def schedule(self):
        s, sel = self.session, self.session.selection
        if s.live and self.preview.drag is None:      # (during a drag the preview draws the handles from its own state)
            self.preview.set_scene(s.shown_view(self.t_us()), self.t_us(), sel.primary, sel.ids)
        if self.source is not None:
            self.source.request()

    def on_params(self, cid, group, values):
        t = self.t_us()
        label = "調整大小" if group == "multi" else "旋轉" if "rotation" in values else "縮放" if "scale" in values else \
            "中心點" if "pivot_x" in values else "移動位置"

        def set_all(level):
            if group == "transform" and "pivot_x" in values and project.is_group(edit.find(level, cid)[1]):
                grouppivot.move(edit._root(level), level, cid, (values["pivot_x"], values["pivot_y"]), t)
                return                                     # (its picture stays where it is)
            for g, vals in (values.items() if group == "multi" else [(group, values)]):
                for key, v in vals.items():
                    edit.set_param(level, cid, g, key, edit.pivot_value(level, cid, g, key, v, t), t)
        self._apply(label, set_all)

    def on_text(self, cid, words):
        self._apply("編輯文字", lambda lvl: edit.set_text(lvl, cid, content=words), merge="type:" + cid)

    def _apply(self, label, fn, merge=None):
        try:
            return self.session.apply(label, fn, merge=merge)
        except edit.EditError:                         # (the history has put the project back)
            self.session.set_live(None)
            return None

    def on_moves(self, moves):
        t = self.t_us()

        def set_all(level):
            for cid, vals in moves.items():
                for key, v in vals.items():
                    edit.set_param(level, cid, "transform", key, v, t)
        self._apply("移動位置", set_all)
