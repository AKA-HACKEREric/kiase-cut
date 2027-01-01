"""The canvas: KiaseCut's Preview (kiasecut/ui/preview.py) as a static canvas showing a whole page - every artboard at its
own place and what lies on the pasteboard - through the library's canvas interaction layer (kiasecut/ui/canvas.py,
WALLS.md #4, #8, #10).

The Preview edits one level: the session's open one (an artboard or the pasteboard: the one last clicked in, the one that
holds the selection). Its canvas is that level, its pictures come from a StaticFrameSource (LevelSource here) as before.
Everything else of the page is drawn round it by two hooks of the Preview (paint_under / paint_over):

    Canvas          the Preview kept in step with the session; the page <-> widget geometry (to_widget, to_page,
                    board_rect); which level a click is in (level_at) and the open level following it; the artboards'
                    own interaction (labels, handles, the artboard tool); the view kept in place when the open level
                    changes (the Preview's zoom / pan are counted from its canvas, which is then another one)
    LevelPictures   what is drawn where, per level other than the open one: plan(kid) says which part of it the screen
                    shows and at how many px, picture(kid) draws that (the core's CPU renderer), paint(painter, kid)
                    puts the last picture where the level is now. Only levels in view are drawn. (The one place to
                    change when the picture source under the canvas becomes a cached, layered one.)
    LevelSource     the open level's StaticFrameSource: its fill and 剪輯內容, how far round it is drawn (all the page
                    while it is not clipped or something of it is dragged: a layer dragged off its artboard stays in
                    sight), the layers being dragged drawn outside a clipped artboard.

Lunacy's way round the canvas is the layer's Navigation.
"""
import hashlib
import io
import math
import pickle

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPen, QRegion
from PySide6.QtWidgets import QLineEdit

from kiasecut import edit, fonts, fx, gpu, render, theme
from kiasecut.ui import preview as pvmod

from . import comppanel
from kiasecut.ui.canvas import SETTLE_MS, Navigation, SessionCanvas, StaticFrameSource
from kiasecut.ui.layerpictures import Layered
from kiasecut.ui.preview import Preview

from . import boardpaint, document

ARTBOARD_FILL = "#ffffff"
MARGIN = 0.25            # how much of what lies round a clipped artboard is drawn (a fraction of it on every side)
MARGIN_MAX = 200.0       # ... and of a level that is not clipped, at most (as far as the page reaches from it otherwise)
PIXEL_GRID = 500.0       # 像素格線: shown from this zoom % on (Lunacy's)
ZOOM_RANGE = (1.0, 25600.0)     # the zoom % the view stays within, whichever artboard is open
WHOLE_PX = 2048          # a level other than the open one is drawn whole while it is no bigger than this on the screen (its
#                          longer side, device px); past it only the part the screen shows
PAD = 64                 # ... and this many device px round that part
PICTURES_BYTES = 384 << 20      # the other levels' pictures kept; past it those out of view go
BUDGET = 0.025           # seconds of drawing layers before the canvas shows what it has and goes on the next turn (layerpictures)
LABEL_GAP = 4            # between an artboard's name and its top edge (px)
HANDLE = 7               # an artboard's resize handle (px)
DRAG_PX = 3              # a press becomes a drag once the pointer has moved this far
ARTBOARD_MIN = 8         # the smallest artboard the artboard tool drags out (px of the page)
SELECT = "#4c8dff"       # the picked artboard's outline and name
GUIDE = "#ff2d6f"        # the lines a drag snaps to and the equal gaps (seen on white artboards and on the dark workspace alike)
DESIGN_MARKS = {"frame": SELECT, "frame_inner": SELECT, "handle": "#ffffff", "handle_edge": SELECT, "rot_handle": "#ffffff",
                "group_kids": SELECT, "multi": SELECT, "multi_box": SELECT, "marquee": SELECT, "marquee_fill": SELECT + "22",
                "marquee_hit": SELECT, "guide": GUIDE, "guide_dash": False, "gap": GUIDE, "gap_edge": "#ffffff",
                "gap_fill": GUIDE + "26", "label": SELECT, "label_on": "#ffffff"}      # (Preview.marks: KiaseCut's are white)

BACKGROUND = False       # the other levels' pictures drawn on a thread of their own (Painter): the program itself turns it on
#                          (__main__); a test, a screenshot run draw them where they ask, one after another, as before

Navigator = Navigation   # (the skeleton's name for it)
SIDES = {(-1, -1): Qt.SizeFDiagCursor, (1, 1): Qt.SizeFDiagCursor, (1, -1): Qt.SizeBDiagCursor, (-1, 1): Qt.SizeBDiagCursor,
         (0, -1): Qt.SizeVerCursor, (0, 1): Qt.SizeVerCursor, (-1, 0): Qt.SizeHorCursor, (1, 0): Qt.SizeHorCursor}


def hexa_colour(spec):
    """#rrggbb or #rrggbbaa (alpha last) as a QColor."""
    c = QColor(spec[:7])
    if len(spec) == 9:
        c.setAlpha(int(spec[7:], 16))
    return c


def digest(*what):
    """Bytes that are the same for the same content (whichever dicts are one object), or None."""
    out = io.BytesIO()
    pickler = pickle.Pickler(out, pickle.HIGHEST_PROTOCOL)
    pickler.fast = True
    try:
        pickler.dump(what)
    except (ValueError, RecursionError, pickle.PicklingError, TypeError):
        return None
    return hashlib.blake2b(out.getbuffer(), digest_size=16).digest()


_CHECKER = []


def checker():
    """A brush of light grey and white squares (what is see-through, as image editors show it)."""
    if not _CHECKER:
        from PySide6.QtGui import QBrush, QPixmap
        pm = QPixmap(16, 16)
        pm.fill(QColor("#ffffff"))
        q = QPainter(pm)
        q.fillRect(0, 0, 8, 8, QColor("#e6e6e9"))
        q.fillRect(8, 8, 8, 8, QColor("#e6e6e9"))
        q.end()
        _CHECKER.append(QBrush(pm))
    return _CHECKER[0]


class LevelSource(StaticFrameSource):
    """The open level's pictures (see the module notes)."""

    def __init__(self, canvas, session):
        self.canvas = canvas
        super().__init__(session.shown_view, lambda: session.frame_us, MARGIN, under=canvas._under, moving=session.live_ids,
                         sharp=True)                    # (zoomed in: what the screen shows, at its own px)
        self.layered = Layered(self.renderer)           # the levels drawn layer by layer, each layer's picture kept
        self.budget = BUDGET                            # (None: every layer drawn before the picture is given - redraw())
        self._budgeted = False                          # the picture being drawn is the canvas's own (picture())
        self._more = False                              # ... and layers of it are still to be drawn
        self._small = False                             # the picture being drawn is the small whole one under a part (back())
        self._mine = None                               # (what it was drawn from, the last picture given): picture()
        self._going_on = False                          # the timer is running only to draw the layers still to draw
        self._whole = False                             # (_finish: what is dragged out of the artboard, drawn where it is)
        self._margin = None                             # (_cut: the margin drawn with, for a while)

    def fx(self):
        """Whether the open level is an artboard with effects of its own (document.board_fx): drawn whole, as one object."""
        s = self.canvas.session
        return not s.on_pasteboard() and document.board_fx(s.level())

    def layers(self, v, geo, t_us, budget=None, reuse=False):
        """The view drawn layer by layer (layerpictures.Layered) as _render draws it, or None when its layers do not
        stay apart. reuse: from the pictures the layers have at any size (a small picture: Layered.render)."""
        if self.fx():
            return None
        width, part, height = geo if isinstance(geo, tuple) else (geo, None, None)
        h = height if part else max(36, round(width * v["height"] / v["width"]))
        r = self.renderer
        with gpu.ui_lock:                                # (the thread of BACKGROUND and this one take turns)
            was = gpu.enabled
            gpu.enabled = False
            r.sharp, r.square = True, self.sharp         # (a layer's picture is one for the whole and for a part: always from its outlines)
            try:
                img = self.layered.render(v, round(t_us * v["fps"] / 1_000_000), width, h, margin=0.0 if part else self.margin,
                                          region=part, budget=budget, reuse=reuse, stamp=self.canvas.stamp)
            finally:
                gpu.enabled = was
                r.sharp = r.square = False
        if img is not None and budget is not None and self.layered.pending:
            self._more = True
        return img

    def small(self, v, w, h, budget=None):
        """Level view v as a small picture (w x h, no margin) from the pictures its layers have (a thumbnail), or None.
        budget: as Layered.render's (the layers that have no picture yet: layered.pending of them left out)."""
        r = self.renderer
        gpu.ui_lock.acquire()
        r.sharp, r.square = True, self.sharp
        try:
            return self.layered.render(v, 0, w, h, reuse=True, stamp=self.canvas.stamp, budget=budget)
        finally:
            r.sharp = r.square = False
            gpu.ui_lock.release()

    def _render(self, v, geo, t_us):
        return self._in_cut(v, geo, lambda g: self._render_as(v, g, t_us))

    def _in_cut(self, v, geo, draw, box=None):
        """draw(geo) - a picture, or None - as _cut says: only the artboard and round it (box: only that), laid in a clear
        picture of geo."""
        cut = self._cut(v, geo, box) if box is not None else None if self._whole else self._cut(v, geo)
        if cut is None:
            return draw(geo)
        inner, size, at, rect = cut
        img = None
        if inner is not None:
            was, self._margin = self._margin, (MARGIN if not isinstance(inner, tuple) else None)
            try:
                img = draw(inner)
            finally:
                self._margin = was
            if img is None:
                return None
        out = QImage(*size, QImage.Format_ARGB32_Premultiplied)
        out.fill(Qt.transparent)
        if img is not None:
            p = QPainter(out)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawImage(*at, img)
            p.end()
        if rect is not None:
            out.setText("rect", repr(rect))
        return out

    def _render_as(self, v, geo, t_us):
        if self.fx():                                   # (its fill, layers and outline as one clip with its effects)
            s = self.canvas.session
            v = document.board_view(s.root, s.kid, v)
        r = self.renderer
        was, r.draft = r.draft, bool(self.canvas.session.live)     # (dragging: a big 毛玻璃 worked out smaller - render.draft_factor)
        try:
            img = self.layers(v, geo, t_us, self.budget if self._budgeted else None, reuse=self._small)
            return img if img is not None else super()._render(v, geo, t_us)
        finally:
            r.draft = was

    def _cut(self, v, geo, box=None):
        """An artboard that cuts its content, drawn further round itself than MARGIN (while something is dragged its
        picture reaches over the whole page, so the dragged layer stays in sight off it - _finish): only the artboard and
        MARGIN round it are drawn, the rest is left clear - the artboard cuts it all the same (_under). A drag in an
        artboard of masks drew 2048 x 1144 px a step for 320 x 180 of them (example-filter, 25 %).
        box: (left, top, right, bottom) of the level (fractions of it) to draw instead, of a part.
        None: drawn as asked; else (what is drawn: geo, or None for nothing; the picture's size; where that goes in it,
        whole px; its "rect" text or None)."""
        s = self.canvas.session
        if box is None and (s.on_pasteboard() or not s.level().get("design_clip", True) or self.fx()):
            return None
        bx0, by0, bx1, by1 = box or (-MARGIN, -MARGIN, 1 + MARGIN, 1 + MARGIN)
        width, part, height = geo if isinstance(geo, tuple) else (geo, None, None)
        h = height if part else max(36, round(width * v["height"] / v["width"]))
        if part:
            x0, y0, x1, y1 = part
            fw, fh, _tx, _ty, rect = render.frame_geometry(width, h, region=part)

            def snap(lo, hi, size, b0, b1):               # (the part of [lo, hi] within [b0, b1], on whole px of the picture)
                a = lo + math.floor(max(0.0, b0 - lo) * size) / size
                b = lo + math.ceil((min(hi, b1) - lo) * size) / size
                return a, min(b, hi)
            sx0, sx1 = snap(x0, x1, width, bx0, bx1)
            sy0, sy1 = snap(y0, y1, h, by0, by1)
            if (sx0, sy0, sx1, sy1) == (x0, y0, x1, y1):
                return None
            at = (round((sx0 - x0) * width), round((sy0 - y0) * h))
            if sx1 - sx0 <= 0 or sy1 - sy0 <= 0:
                return None, (fw, fh), at, rect
            return (width, (sx0, sy0, sx1, sy1), height), (fw, fh), at, rect
        m = self.margin
        if m <= MARGIN or box is not None:
            return None
        fw, fh, mx, my, _rect = render.frame_geometry(width, h, m)
        _sw, _sh, sx, sy, _r = render.frame_geometry(width, h, MARGIN)
        return width, (fw, fh), (mx - sx, my - sy), None

    def _loose_box(self, v, held):
        """Where the layers of tracks held (being dragged) are, with room for what an effect spreads round them (fractions
        of the level, as _cut's box); "inside": all within the artboard, nothing of them to draw off it; None: not known."""
        try:
            ext = document.extents(document.boxes(dict(v, tracks=held)))
        except Exception:
            return None
        if ext is None:
            return "inside"
        W, H = v["width"], v["height"]
        if ext[0] >= 0 and ext[1] >= 0 and ext[2] <= W and ext[3] <= H:
            return "inside"
        grow = 0.25 * max(ext[2] - ext[0], ext[3] - ext[1]) + 8         # (as LevelPictures.reach: an effect's glow)
        return (ext[0] - grow) / W, (ext[1] - grow) / H, (ext[2] + grow) / W, (ext[3] + grow) / H

    def _split(self, v, geo, t_us, ids):
        """(what is dragged: only its layers are drawn again and the last picture mended - Layered - where the layers
        stay apart; else the library's below / between / above)"""
        if self.fx():
            return None
        img = self._in_cut(v, geo, lambda g: self.layers(v, g, t_us, self.budget if self._budgeted else None))
        return img if img is not None else super()._split(v, geo, t_us, ids)

    def picture(self, width, part=None, height=None):
        """(layer by layer where the level's layers stay apart: no need to look the whole view through to know whether
        it changed - the layers know; else the library's way)"""
        v, t = self.view(), self.t_us()
        geo = (width, part, height) if part else width
        self._more, self._budgeted = False, True
        try:
            img = self.layers(v, geo, t, self.budget)
        finally:
            self._budgeted = False
        if img is None:
            self._mine = None
            return super().picture(width, part, height)
        lvl = self.canvas.session.level()
        key = (geo, self.margin, t, self.canvas.stamp, bool(self.canvas.session.live_ids()), lvl.get("design_fill_on", True),
               lvl.get("design_fill"), lvl.get("design_clip", True), digest(lvl.get("design_paint"), lvl.get("design_effects")))
        if self.layered.same and self._mine is not None and self._mine[0] == key:
            return self._mine[1]                        # (nothing changed: the picture it gave)
        img = self._finish(img, geo)
        self._last = None
        self._mine = None if self._more else (key, img)
        self._going_on = self._more and not self.settle.isActive()
        if self._going_on:                              # layers still to draw: more follows (the view is moving: once it rests)
            self.timer.start()
        return img

    def _render_width(self, w):
        super()._render_width(w)
        self._wait()

    def _region(self, region):
        super()._region(region)
        self._wait()

    def _wait(self):
        """A zoom or pan step: the layers that were still to draw are for another size or part now - once the view rests.
        (Only that going on: a picture asked for because the document changed is drawn as ever.)"""
        if self._going_on and self.settle.isActive():
            self.timer.stop()
            self._going_on = False

    def forget(self):
        super().forget()
        self.layered.forget()
        self._mine = None

    @property
    def margin(self):
        return self.canvas.margin() if self._margin is None else self._margin

    @margin.setter
    def margin(self, _value):
        pass

    def back(self, width):
        """(the whole picture under a part: no bigger for a level drawn far round itself)"""
        self._small = True                              # (from the layers' pictures as they are: it shows only where the part does not reach)
        try:
            return super().back(max(16, round(width * (1 + 2 * MARGIN) / (1 + 2 * self.margin))))
        finally:
            self._small = False

    def _finish(self, img, geo):
        """... and what is being dragged out of an artboard that cuts its content: drawn outside it too, so it stays in
        sight on its way to another artboard or the pasteboard."""
        out = super()._finish(img, geo)
        s = self.canvas.session
        ids = s.live_ids()
        lvl = s.level()
        if not ids or s.on_pasteboard() or not lvl.get("design_clip", True) or self.fx():
            return out
        v = self.view()
        held = [t for t in v["tracks"] if any(c["id"] in ids for c in t["clips"])]
        box = self._loose_box(v, held) if held else "inside"
        if box == "inside":
            return out
        was, self._budgeted, self._whole = self._budgeted, False, True
        try:
            lv = dict(v, tracks=held)
            loose = self._in_cut(lv, geo, lambda g: self._render_as(lv, g, self.t_us()), box) if box else self._render(lv, geo, self.t_us())
        finally:
            self._budgeted, self._whole = was, False
        texts = {k: out.text(k) for k in ("rect", "margin", "screen") if out.text(k)}
        if isinstance(geo, tuple):
            width, (x0, y0, _x1, _y1), height = geo
            board = QRectF(-x0 * width, -y0 * height, width, height)
        else:
            k = self.margin / (1 + 2 * self.margin)
            mx, my = out.width() * k, out.height() * k
            board = QRectF(mx, my, out.width() - 2 * mx, out.height() - 2 * my)
        p = QPainter(out)
        p.setClipRegion(QRegion(out.rect()) - QRegion(board.toAlignedRect()))
        p.drawImage(0, 0, loose)
        p.end()
        for k, t in texts.items():
            out.setText(k, t)
        return out


def pvmod_aim_ms():
    from kiasecut.ui.canvas import AIM_MS
    return AIM_MS


def reachable(root, tracks):
    """{id: compound} of the compounds the clips of tracks show, and those these show (what a view of them needs)."""
    comps, out = root.get("compounds") or {}, {}
    stack = [tracks]
    while stack:
        for tr in stack.pop():
            for c in tr.get("clips") or ():
                if c.get("tracks"):
                    stack.append(c["tracks"])
                cid = c.get("compound_id")
                if cid in comps and cid not in out:
                    out[cid] = comps[cid]
                    stack.append(comps[cid].get("tracks") or [])
                inner = c.get("compound")
                if isinstance(inner, dict) and inner.get("tracks"):
                    stack.append(inner["tracks"])
    return out


class Painter(QObject):
    """The other levels' pictures drawn on one thread of their own (BACKGROUND), as KiaseCut's player draws its frames:
    with a renderer of its own (its pictures, its filters' OpenGL context: made on that thread), from a copy of the level
    (the document may be edited meanwhile), taking turns on the card with the UI thread's own drawing (gpu.ui_lock). An
    artboard of effects and blend modes takes 30 - 300 ms to draw whole, at every zoom, one after another: on the UI
    thread nothing else went on meanwhile - the wheel turned again waited for each of them."""
    done = Signal(object, str, object, object, object)     # the canvas, the level's id, the key asked for, the region, the picture (or None)

    def __init__(self):
        super().__init__()
        from concurrent.futures.thread import ThreadPoolExecutor
        self.pool = ThreadPoolExecutor(1, "artboard pictures")
        self.renderer = self.layered = None             # (made on the thread)
        self.done.connect(lambda cv, kid, key, region, img: cv._painted(kid, key, region, img))

    def ask(self, canvas, kid, key, plan, view, fx_on):
        self.pool.submit(self._job, canvas, kid, key, dict(plan), view, fx_on)

    def _job(self, canvas, kid, key, plan, view, fx_on):
        if canvas._wanted.get(kid) != key:              # (asked for another size meanwhile, or the view moved on: not this one)
            return
        img = None
        try:
            with gpu.ui_lock:
                if canvas._wanted.get(kid) != key:      # (... while it waited for its turn)
                    return
                if self.renderer is None:
                    from kiasecut.ui.layerpictures import Layered
                    self.renderer = render.Renderer()
                    self.layered = Layered(self.renderer)
                img = draw_level(self.renderer, self.layered, view, plan, fx_on)
        except Exception:                               # (a level that cannot be drawn does not take the thread with it)
            img = None
        self.done.emit(canvas, kid, key, plan["region"], img)

    def stop(self):
        self.pool.shutdown(wait=True, cancel_futures=True)


_painter = None


def painter():
    global _painter
    if _painter is None:
        _painter = Painter()
    return _painter


def stop_painter():
    """Before the program ends: the thread done with what it is drawing, the rest let go."""
    global _painter
    if _painter is not None:
        _painter.stop()
        _painter = None


def draw_level(r, layered, view, plan, fx_on):
    """Level view's picture for plan (LevelPictures.plan) with renderer r: layer by layer where its layers stay apart
    (layered: a Layered of r's), whole otherwise (fx_on: an artboard with effects of its own, view its board_view)."""
    whole = plan["region"] == (0.0, 0.0, 1.0, 1.0)
    size, region = (plan["size"], None) if whole else (plan["full"], plan["region"])
    was = gpu.enabled
    gpu.enabled = False
    r.sharp, r.square = True, True
    try:
        img = None if fx_on else layered.render(view, 0, *size, region=region)   # (layer by layer, each kept)
        if img is None:
            r.sharp = not whole
            img = r.render(view, 0, *size, alpha=True, region=region)
        return img
    finally:
        gpu.enabled = was
        r.sharp = r.square = False


class LevelPictures:
    """The pictures of the page's levels other than the open one: what is drawn where, per level.

    plan(kid)      None when nothing of level kid is in view; else {"region": (left, top, right, bottom) of it to draw, as
                   fractions of it, "size": (w, h) the picture's px, "full": (w, h) the whole level's px at that scale}
    picture(kid)   draws that now (when what it would be drawn from changed) and keeps it
    paint(p, kid)  the level's fill, its last picture where the level is now (scaled while the view moves), its edge
    """

    def __init__(self, canvas):
        self.canvas = canvas
        self.pics = {}                  # kid -> {"key", "img", "region"}
        self._sigs = {}                 # kid -> (generation, digest of what it is drawn from)
        self._snaps = {}                # kid -> (its signature, a copy of its view, fx): snapshot()
        self.generation = 0             # goes up when the document may have changed
        self.drawn = 0                  # how many pictures were drawn (the tests, the bench)

    def snapshot(self, kid):
        """(a copy of the view level kid is drawn from, whether as an artboard with effects) for the thread to draw from,
        kept while the level stays as it is: the level, the compounds its clips show - not the whole document."""
        import copy
        cv = self.canvas
        sig = self.signature(kid)
        got = self._snaps.get(kid)
        if got is None or sig is None or got[0] != sig:
            fx_on = self.fx(kid)
            view = document.board_view(cv.root, kid) if fx_on else document.artboard_view(cv.root, kid)
            comps = reachable({"compounds": view.get("compounds") or {}}, view["tracks"])
            got = self._snaps[kid] = (sig, copy.deepcopy(dict(view, compounds=comps)), fx_on)
        return got[1], got[2]

    # -- what is in view -----------------------------------------------------------------------------
    def clipped(self, kid):
        cv = self.canvas
        lvl = cv.root["compounds"][kid]
        return not document.is_pasteboard(cv.root, kid) and bool(lvl.get("design_clip", True)) and not document.board_fx(lvl)

    def fx(self, kid):
        cv = self.canvas
        return not document.is_pasteboard(cv.root, kid) and document.board_fx(cv.root["compounds"][kid])

    def reach(self, kid):
        """The widget rectangle level kid's picture may show in: the artboard, or - not clipped - round its layers."""
        cv = self.canvas
        r = cv.board_rect(kid)
        if self.clipped(kid):
            return r
        if self.fx(kid):                                # (its effects reach round it: a shadow, a glow)
            g = MARGIN * max(r.width(), r.height())
            return r.adjusted(-g, -g, g, g)
        ext = cv.extents(kid)
        board = not document.is_pasteboard(cv.root, kid)
        if ext is None:
            return r if board else QRectF()
        k = cv.scale()
        x, y = cv.session.origin(kid)
        a, b = cv.to_widget(x + ext[0], y + ext[1]), cv.to_widget(x + ext[2], y + ext[3])
        grow = 0.25 * max(b.x() - a.x(), b.y() - a.y()) + PAD * k        # (an effect's glow round a layer)
        out = QRectF(a, b).adjusted(-grow, -grow, grow, grow)
        return out.united(r) if board else out

    def plan(self, kid):
        cv = self.canvas
        pv = cv.preview
        dpr = pv.devicePixelRatioF()
        r = cv.board_rect(kid)
        seen = self.reach(kid).intersected(QRectF(pv.rect()).adjusted(-PAD, -PAD, PAD, PAD))
        if seen.isEmpty() or r.width() <= 0:
            return None
        full = (r.width() * dpr, r.height() * dpr)
        if self.clipped(kid) and max(full) <= WHOLE_PX:
            return {"region": (0.0, 0.0, 1.0, 1.0), "size": (max(1, round(full[0])), max(1, round(full[1]))), "full": full}
        x0, y0 = math.floor((seen.left() - r.x()) * dpr), math.floor((seen.top() - r.y()) * dpr)
        x1, y1 = math.ceil((seen.right() - r.x()) * dpr), math.ceil((seen.bottom() - r.y()) * dpr)
        return {"region": (x0 / full[0], y0 / full[1], x1 / full[0], y1 / full[1]), "size": (x1 - x0, y1 - y0), "full": full}

    def signature(self, kid):
        got = self._sigs.get(kid)
        if got is None or got[0] != self.generation:
            cv = self.canvas
            lvl = cv.root["compounds"][kid]
            got = self._sigs[kid] = (self.generation, digest(lvl["tracks"], lvl["width"], lvl["height"], cv.root.get("rack"),
                                                             lvl.get("design_effects") or None,
                                                             (lvl.get("design_paint"), lvl.get("design_fill"), lvl.get("design_fill_on"),
                                                              lvl.get("design_clip")) if self.fx(kid) else None))
        return got[1]

    def key(self, kid, plan):
        sig = self.signature(kid)
        return None if sig is None else (sig, plan["region"], plan["size"], fonts.map_key(), fx.generation)

    def stale(self, kid):
        """Whether level kid, in view, has no picture of what it is now at the size the screen shows it."""
        plan = self.plan(kid)
        if plan is None:
            return False
        got = self.pics.get(kid)
        key = self.key(kid, plan)
        return got is None or key is None or got["key"] != key

    # -- drawing -------------------------------------------------------------------------------------
    def picture(self, kid):
        cv = self.canvas
        plan = self.plan(kid)
        if plan is None:
            return None
        key = self.key(kid, plan)
        got = self.pics.get(kid)
        if got is not None and key is not None and got["key"] == key:
            return got["img"]
        fx_on = self.fx(kid)
        view = document.board_view(cv.root, kid) if fx_on else document.artboard_view(cv.root, kid)
        try:
            with gpu.ui_lock:                           # (the thread of BACKGROUND and this one take turns)
                img = draw_level(cv.source.renderer, cv.source.layered, view, plan, fx_on)
        except Exception:                               # (a level that cannot be drawn does not take the canvas with it)
            img = None
        self.drawn += 1
        if img is not None:
            self.pics[kid] = {"key": key, "img": img, "region": plan["region"]}
        return img

    def paint(self, p, kid):
        cv = self.canvas
        lvl = cv.root["compounds"][kid]
        r = cv.board_rect(kid)
        board = not document.is_pasteboard(cv.root, kid)
        seen = self.reach(kid)
        if not seen.intersects(QRectF(cv.preview.rect())):
            return
        if board and (boardpaint.opacity(lvl) < 1.0 or lvl.get("design_blend", "normal") not in ("normal", "pass_through")):
            laid_on(p, seen.intersected(QRectF(cv.preview.rect())), lvl, cv.preview.devicePixelRatioF(), lambda q: self._paint(q, kid))
        else:
            self._paint(p, kid)
        if board:
            p.setPen(QPen(QColor(pvmod.CANVAS_EDGE), 1))
            p.setBrush(Qt.NoBrush)
            if boardpaint.radius(lvl) > 0:
                p.save()
                p.setRenderHint(QPainter.Antialiasing)
                p.drawPath(boardpaint.clip_path(r.adjusted(-0.5, -0.5, 0.5, 0.5), lvl))
                p.restore()
            else:
                p.drawRect(r.adjusted(-0.5, -0.5, 0.5, 0.5))

    def _paint(self, p, kid):
        cv = self.canvas
        lvl = cv.root["compounds"][kid]
        r = cv.board_rect(kid)
        board = not document.is_pasteboard(cv.root, kid) and not self.fx(kid)    # (an artboard with effects: all in its picture)
        if board:
            boardpaint.draw_fill(p, r, lvl)
        got = self.pics.get(kid)
        if got is not None:
            x0, y0, x1, y1 = got["region"]
            dest = QRectF(r.x() + r.width() * x0, r.y() + r.height() * y0, r.width() * (x1 - x0), r.height() * (y1 - y0))
            img = got["img"]
            dpr = cv.preview.devicePixelRatioF()
            p.save()
            if self.clipped(kid):
                if boardpaint.radius(lvl) > 0:
                    p.setClipPath(boardpaint.clip_path(r, lvl), Qt.IntersectClip)
                else:
                    p.setClipRect(r, Qt.IntersectClip)
            if abs(img.width() - dest.width() * dpr) < 1.0 and abs(img.height() - dest.height() * dpr) < 1.0:
                if img.devicePixelRatio() != dpr:
                    img.setDevicePixelRatio(dpr)
                p.drawImage(QPointF(round(dest.x() * dpr) / dpr, round(dest.y() * dpr) / dpr), img)
            else:
                if img.devicePixelRatio() != 1.0:
                    img.setDevicePixelRatio(1.0)
                p.setRenderHint(QPainter.SmoothPixmapTransform, dest.width() * dpr < img.width())
                p.drawImage(dest, img)
            p.restore()
        if board:
            boardpaint.draw_stroke(p, r, lvl)

    def forget(self, keep):
        """Pictures of levels that are gone go; past PICTURES_BYTES so do those of levels out of view."""
        for kid in [k for k in self.pics if k not in keep]:
            del self.pics[kid]
            self._sigs.pop(kid, None)
        for kid in [k for k in self._snaps if k not in keep]:
            del self._snaps[kid]
        if sum(g["img"].sizeInBytes() for g in self.pics.values()) > PICTURES_BYTES:
            for kid in [k for k in self.pics if self.plan(k) is None]:
                del self.pics[kid]


def laid_on(p, rect, lvl, dpr, draw):
    """draw(painter) - what an artboard paints inside widget rect - drawn on a picture of its own first, then laid with
    painter p at the artboard's opacity and in its blend mode (how a layer is laid: all of it at once)."""
    rect = rect.toAlignedRect()
    if rect.isEmpty():
        return
    img = QImage(max(1, round(rect.width() * dpr)), max(1, round(rect.height() * dpr)), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    q = QPainter(img)
    q.translate(-rect.x(), -rect.y())
    draw(q)
    q.end()
    p.save()
    p.setOpacity(p.opacity() * boardpaint.opacity(lvl))
    p.setCompositionMode(render.BLEND_OPS.get(lvl.get("design_blend", "normal"), QPainter.CompositionMode_SourceOver))
    p.drawImage(rect.topLeft(), img)
    p.restore()


class _EscKey(QObject):
    """(Esc in an artboard's name field: what was typed is dropped)"""

    def __init__(self, canvas, parent):
        super().__init__(parent)
        self.canvas = canvas

    def eventFilter(self, obj, e):
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self.canvas.end_rename(False)
            return True
        return False


class Canvas(SessionCanvas):
    """Owns a Preview and keeps it in step with a DesignSession (see the module notes)."""
    pageShown = Signal()                    # another page is shown: the window fits it
    componentDropped = Signal(str, float, float)    # a component dragged from the 元件 list let go: its id, the page point
    toolClicked = Signal(str, QPointF)              # 圖片 / 滴管: a click on the canvas with that tool (the widget point)
    sliceDrawn = Signal(float, float, float, float)  # 切圖工具: a rectangle dragged out (page px: x, y, w, h)
    slicePicked = Signal(str, str)                  # a slice's name clicked: its artboard, its id

    def __init__(self, session):
        pv = Preview(interactive=True)
        pv.accept_media = True                             # (a static compound's layers: what MainWindow._update_layers sets)
        pv.canvas_fill = None                              # (an artboard's fill is its own; a see-through one shows the workspace)
        pv.dim_outside = False
        self._ready = False
        self.tools = None                                  # the window's Tools (which tool is in use)
        self.pictures = LevelPictures(self)
        self.drag = None                                   # an artboard being moved / sized / dragged out: {"kind", ...}
        self.editor = None                                 # the field an artboard's name is typed in
        self._shown = None                                 # (kid, x, y, width, height) of the level the Preview shows
        self._view = None                                  # (widget px per page px, where the page's (0, 0) is on the widget)
        self._page = None
        self._extents = {}                                 # kid -> (generation, extents of its layers)
        self._eat_release = False
        self.todo = []
        self._wanted = {}                                  # level id -> the key of the picture asked of the thread (BACKGROUND)
        self._aimed = None                                 # (zoom, pan x, pan y) the view glides to that they were asked for (_aim)
        self.stamp = 0                                     # goes up at every change of the document (before anything is drawn of it)
        session.changed.connect(self._changed_first)       # (connected before SessionCanvas's refresh: it runs first)
        session.levelChanged.connect(self._changed_first)  # (... and this one comes before `changed`)
        source = LevelSource(self, session)
        super().__init__(session, pv, source)
        source.setParent(self)
        self.settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self.settle.timeout.connect(self.queue)
        self.worker = QTimer(self, singleShot=True, interval=0)
        self.worker.timeout.connect(self._draw_next)
        self.aim = QTimer(self, singleShot=True, interval=pvmod_aim_ms())
        self.aim.timeout.connect(self._ask_ahead)
        self._ready = True
        pv.paint_under, pv.paint_over = self.paint_under, self.paint_over
        pv.extra_snap = self.grid_snap                     # (佈局指南: drags settle on the open artboard's columns and rows)
        self.show_grids = True                             # 版面格線 (更多選項): the artboards' layout grids drawn
        self.show_slices = True                            # 切圖 (更多選項): the slices' outlines and names drawn (and picked)
        self.picked_slice = None                           # (artboard id, slice id) of the slice picked (window.pick_slice)
        pv.marks = dict(pvmod.MARKS, **DESIGN_MARKS)
        pv.boxes_stamp = lambda: self.pictures.generation    # (the layers' outlines measured once per change, not per paint)
        pv.track_digest = lambda tr: source.layered.digests.of(tr, self.stamp)      # (one look at each layer per change)
        pv.installEventFilter(self)
        pv.regionChanged.connect(self._view_moved)
        session.changed.connect(self._content_changed)       # (after refresh(): SessionCanvas connected that one first)
        self._look()
        self._shown = self._shown_now()
        self._page = session.page
        self._limits()

    # -- the document ----------------------------------------------------------------------------------
    root = property(lambda self: self.session.root)

    @property
    def renderer(self):
        return self.source.renderer

    def redraw(self):
        """Draw the page now (not once the event loop comes round), even if nothing it is drawn from changed."""
        self.source.forget()
        budget, self.source.budget = self.source.budget, None      # (all of it, now)
        try:
            self.source.draw()
        finally:
            self.source.budget = budget
        self.pictures.pics.clear()
        self.draw_all()

    def extents(self, kid):
        """(left, top, right, bottom) round level kid's layers on its own canvas, or None."""
        got = self._extents.get(kid)
        if got is None or got[0] != self.pictures.generation:
            got = self._extents[kid] = (self.pictures.generation, document.extents(document.boxes(self.root["compounds"][kid])))
        return got[1]

    def margin(self):
        """How far round the open level its picture reaches (a fraction of it): MARGIN for an artboard that cuts its
        content; as far as the page goes (and twice the level more) for one that does not, for the pasteboard, and while
        something is dragged."""
        s = self.session
        lvl = s.level()
        if not s.on_pasteboard() and lvl.get("design_clip", True) and not s.live:
            return MARGIN
        b = document.page_bounds(self.root, s.page) or (0, 0, 0, 0)
        x, y = s.origin()
        w, h = lvl["width"], lvl["height"]
        far = max((x - b[0]) / w, (b[2] - x - w) / w, (y - b[1]) / h, (b[3] - y - h) / h, 0.0)
        return float(min(MARGIN_MAX, math.ceil(far + 2.0)))

    def _under(self, p, board):
        """(a video's canvas is black round the picture: the margin is drawn clear instead, so the workspace colour shows
        there, and the artboard gets its own fill under its layers - KiaseCut's levels have none)
        (its fill: design_fill / design_fill_on; 剪輯內容 design_clip: what lies outside the artboard is not drawn)"""
        s = self.session
        if s.on_pasteboard():
            return
        lvl = s.level()
        if document.board_fx(lvl):                         # (its fill, outline and corners are in its picture, with its effects)
            return
        boardpaint.draw_fill(p, board, lvl, checker() if s.editing() else None)   # (a component: see-through, on a light chequer)
        if lvl.get("design_clip", True):
            if boardpaint.radius(lvl) > 0:
                p.setClipPath(boardpaint.clip_path(board, lvl))
            else:
                p.setClipRect(board)

    # -- geometry: the page on the widget --------------------------------------------------------------
    def _shown_now(self):
        s = self.session
        x, y = s.origin()
        return (s.kid, x, y, self.preview.W, self.preview.H)

    def scale(self):
        """Widget px per page px."""
        return self.preview.canvas_rect().width() / max(1, self.preview.W)

    def to_widget(self, x, y):
        """Page point (x, y) on the widget."""
        _kid, bx, by, _w, _h = self._shown or self._shown_now()
        r, k = self.preview.canvas_rect(), self.scale()
        return QPointF(r.x() + (x - bx) * k, r.y() + (y - by) * k)

    def to_page(self, pos):
        """(x, y) of the page under widget point pos."""
        _kid, bx, by, _w, _h = self._shown or self._shown_now()
        x, y = self.preview.to_canvas(QPointF(pos))
        return x + bx, y + by

    def board_rect(self, kid):
        """Where level kid is on the widget."""
        x, y, w, h = document.rect_of(self.root, kid)
        k = self.scale()
        a = self.to_widget(x, y)
        return QRectF(a.x(), a.y(), w * k, h * k)

    def label_text(self, kid):
        lvl = self.root["compounds"][kid]
        return f"{lvl.get('name', '')}  {lvl['width']}×{lvl['height']}"

    def label_rect(self, kid):
        """Where artboard kid's name and size are written: above its top left corner, no wider than it."""
        fm = QFontMetricsF(self.preview.font())
        r = self.board_rect(kid)
        w = min(fm.horizontalAdvance(self.label_text(kid)) + 2, max(0.0, r.width()))
        return QRectF(r.x(), r.y() - fm.height() - LABEL_GAP, w, fm.height())

    def label_at(self, pos):
        """The artboard whose name is under widget point pos (the top one), or None."""
        for kid in reversed(self.session.boards()):
            r = self.label_rect(kid)
            if r.width() >= 12 and r.adjusted(0, -2, 0, LABEL_GAP).contains(QPointF(pos)):
                return kid
        return None

    def handles(self):
        """[((sx, sy), widget point)] of the picked artboard's eight handles (none while several are picked)."""
        s = self.session
        if not s.artboard_selected or len(s.picked_boards()) != 1:
            return []
        r = self.board_rect(s.kid)
        return [((sx, sy), QPointF(r.center().x() + sx * r.width() / 2, r.center().y() + sy * r.height() / 2))
                for sx, sy in SIDES]

    def handle_at(self, pos):
        pos = QPointF(pos)
        return next((side for side, pt in self.handles() if abs(pt.x() - pos.x()) <= HANDLE and abs(pt.y() - pos.y()) <= HANDLE), None)

    def level_at(self, pos):
        """The level a click at widget point pos is in: the open one when a layer of it is there; else the top artboard
        there, or the level not clipped (the pasteboard, an artboard with 剪輯內容 off) that has a layer there; None:
        nothing of the page is there."""
        s, pv = self.session, self.preview
        x, y = pv.to_canvas(QPointF(pos))
        if pv.view and pv._pick_at(x, y) is not None:
            return s.kid
        px, py = self.to_page(pos)
        comps = self.root["compounds"]
        for kid in reversed(s.levels()):
            bx, by, w, h = document.rect_of(self.root, kid)
            board = not document.is_pasteboard(self.root, kid)
            if board and bx <= px < bx + w and by <= py < by + h:
                return kid
            if kid != s.kid and not self.pictures.clipped(kid) and \
                    any(not b.locked and b.contains(px - bx, py - by) for b in document.boxes(comps[kid])):
                return kid
        return None

    # -- the view kept where it is ---------------------------------------------------------------------
    def _view_moved(self, *_):
        """The Preview's view moved (a pan, a zoom): where the page is now; the other levels are drawn for it once it rests."""
        if not self._ready:
            return
        if self._shown is not None and self._shown == self._shown_now():
            self._read_view()
        self.settle.start()
        if not self._aim():
            self._wanted.clear()                           # (what the thread has not begun: for a size already left)
        self._place_editor()

    def _aim(self):
        """Whether the view is gliding (Preview.view_target) with the thread at hand: the other levels' pictures are asked
        of it for where the view will rest - once for each such place - and are there, or on their way, when it gets there."""
        pv = self.preview
        target = pv.view_target() if BACKGROUND and pv is not None else None
        if target is None:
            self._aimed = None
            return False
        z, pan = target
        was = self._aimed
        if was is None or abs(z / was[0] - 1.0) > 1e-3 or abs(pan.x() - was[1]) > 3 or abs(pan.y() - was[2]) > 3:
            self._aimed = (z, pan.x(), pan.y())
            self._wanted.clear()
            self.aim.start()                               # (once it has been the place for a while: a wheel still turning)
        return True

    def _ask_ahead(self):
        pv = self.preview
        if pv is None or not BACKGROUND or self._aimed is None:
            return
        with pv.at_target() as gliding:
            if gliding:
                under, over = self.others()
                self._ask([kid for kid in under + over if self.pictures.stale(kid)])

    def _read_view(self):
        _kid, bx, by, _w, _h = self._shown
        r, k = self.preview.canvas_rect(), self.scale()
        self._view = (k, QPointF(r.x() - bx * k, r.y() - by * k))

    def _restore_view(self):
        """The Preview's zoom / pan set so the page is where it was (they are counted from its canvas: the open level)."""
        if self._view is None:
            return
        k, at = self._view
        pv = self.preview
        _kid, bx, by, w, _h = self._shown
        pv.zoom = max(1e-6, k * w / max(1e-6, pv._fit_size()[0]))
        pv.centre_on(0, 0, QPointF(at.x() + bx * k, at.y() + by * k))

    def _limits(self):
        """The Preview's zoom range (its own counts from the open canvas fitted) as the same % for every level."""
        pv = self.preview
        per = pv._fit_size()[0] / max(1, pv.W) * 100          # (zoom 1 in %)
        pv.zoom_range = (ZOOM_RANGE[0] / per, ZOOM_RANGE[1] / per)

    def _look(self):
        self.preview.canvas_edge = not self.session.on_pasteboard()      # (the pasteboard has no edge: it is the page)

    def refresh(self, *_):
        if not self._ready:
            super().refresh()
            return
        was, page = self._shown, (self._page or {}).get("id")
        self._look()
        super().refresh()                                       # (the open level's scene: another size fits the view to it)
        now = self._shown_now()
        self._page = self.session.page
        same_page = page == (self._page or {}).get("id")
        if now != was:
            self._shown = now
            if same_page:
                self._restore_view()
            else:
                self._view = None
        self._limits()
        self._read_view()
        if was is not None and now[0] != was[0]:                # (another level open: its picture, and the one it leaves, at once)
            self.pictures.generation += 1
            self.pictures.pics.pop(now[0], None)
            if same_page:
                self.source.draw()
                if was[0] in self.session.levels():
                    self.pictures.picture(was[0])
        if not same_page:
            self.pictures.pics.clear()
            self.pageShown.emit()
        self.preview.update()

    def _changed_first(self):
        self.stamp += 1

    def _content_changed(self):
        self.pictures.generation += 1
        self.queue()

    # -- the other levels' pictures ----------------------------------------------------------------------
    def others(self):
        """(the levels under the open one, those over it), from the bottom up."""
        s = self.session
        levels = s.levels()
        i = levels.index(s.kid) if s.kid in levels else len(levels)
        return levels[:i], levels[i + 1:]

    def queue(self):
        """The levels in view whose picture is not what they are now: drawn one a turn of the event loop."""
        if self.preview is None:
            return
        under, over = self.others()
        self.pictures.forget(set(under + over))
        self.todo = [kid for kid in under + over if self.pictures.stale(kid)]
        if BACKGROUND:
            src = self.source
            if self.todo and (src.timer.isActive() or src.settle.isActive()):
                self.todo = []                             # (the open level first - it is what is being looked at, and it is
                self.settle.start()                        #  drawn here: the thread busy with the others would keep it waiting)
                return
            self.todo = self._ask(self.todo)               # (those the thread cannot be asked for: here, as before)
        if self.todo:
            self.worker.start()

    def _ask(self, kids):
        """Ask the thread (Painter) for the pictures of these levels as they are to be now; those it cannot draw."""
        left = []
        for kid in kids:
            plan = self.pictures.plan(kid)
            key = self.pictures.key(kid, plan) if plan is not None else None
            if key is None or kid == self.session.kid:
                left.append(kid)
                continue
            if self._wanted.get(kid) == key:
                continue                                   # (asked for already)
            try:
                view, fx_on = self.pictures.snapshot(kid)
            except Exception:
                left.append(kid)
                continue
            self._wanted[kid] = key
            painter().ask(self, kid, key, plan, view, fx_on)
        return left

    def _painted(self, kid, key, region, img):
        """The thread's picture of level kid (None: it could not be drawn), on the UI thread."""
        if self._wanted.get(kid) == key:
            del self._wanted[kid]
        if self.preview is None or img is None or kid not in self.root.get("compounds", {}):
            return
        if self.pictures.signature(kid) != key[0]:         # (the level changed meanwhile: not what it is now)
            return
        self.pictures.drawn += 1
        self.pictures.pics[kid] = {"key": key, "img": img, "region": region}
        self.preview.update()

    def painting(self):
        """Whether pictures asked of the thread are still to come."""
        return bool(self._wanted)

    def _draw_next(self):
        if self.preview is None or not self.todo:
            return
        if self.settle.isActive():                         # (the view is moving again - the wheel turned between two of them:
            self.todo = []                                 #  a picture for a size already left is 30 - 80 ms the next notch
            return                                         #  waits for; all of them once it rests, queue())
        kid = self.todo.pop(0)
        if kid in self.root.get("compounds", {}) and kid != self.session.kid:
            self.pictures.picture(kid)
            self.preview.update()
        if self.todo:
            self.worker.start()

    def draw_all(self):
        """Every level in view drawn now (a screenshot, a test: not left to the event loop)."""
        self.worker.stop()
        self.settle.stop()
        under, over = self.others()
        for kid in under + over:
            self.pictures.picture(kid)
        self.todo = []
        self.preview.update()

    def stop(self):
        """The canvas is going (its tab closed): nothing more is drawn."""
        for t in (self.settle, self.worker, self.aim, self.source.timer, self.source.settle, self.source.back_timer, self.source.aim):
            t.stop()
        self._wanted.clear()
        self.end_rename(False)
        self.source.preview = None
        self.preview = None

    # -- painting (the Preview's hooks) ------------------------------------------------------------------
    def paint_under(self, p):
        if self.preview is None:
            return
        if self._shown is not None and self._shown == self._shown_now():
            self._read_view()
        s = self.session                                   # (the open artboard laid on the others as a layer: its opacity, blend mode)
        lvl = None if s.on_pasteboard() else s.level()
        blend = (lvl or {}).get("design_blend", "normal")
        self.preview.picture_opacity = boardpaint.opacity(lvl) if lvl else 1.0
        self.preview.picture_mode = render.BLEND_OPS.get(blend) if blend not in ("normal", "pass_through") else None
        for kid in self.others()[0]:
            self.pictures.paint(p, kid)

    def paint_over(self, p):
        if self.preview is None:
            return
        s = self.session
        if not s.on_pasteboard() and not document.board_fx(s.level()):    # (the open artboard's outline: over its layers,
            p.save()                                                         #  under the levels above)
            p.setOpacity(boardpaint.opacity(s.level()))
            boardpaint.draw_stroke(p, self.board_rect(s.kid), s.level())
            p.restore()
        for kid in self.others()[1]:
            self.pictures.paint(p, kid)
        if self.show_grids:
            self.paint_grids(p)
        if self.show_slices:
            self.paint_slices(p)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setFont(self.preview.font())
        fm = QFontMetricsF(p.font())
        seen = QRectF(self.preview.rect())
        picked = s.picked_boards()
        for kid in s.boards():
            r = self.label_rect(kid)
            if r.width() < 12 or not r.intersects(seen) or (self.editor is not None and self.editor.kid == kid):
                continue
            p.setPen(QColor(SELECT) if kid in picked else theme.q("text_muted"))
            p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(self.label_text(kid), Qt.ElideRight, r.width()))
        for kid in picked:
            r = self.board_rect(kid)
            p.setPen(QPen(QColor(SELECT), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(-0.5, -0.5, 0.5, 0.5))
        p.setBrush(QColor("#ffffff"))
        for _side, pt in self.handles():
            p.drawRect(QRectF(round(pt.x()) - HANDLE / 2, round(pt.y()) - HANDLE / 2, HANDLE, HANDLE))
        d = self.drag
        if d and d.get("guides") and d["moved"] and self.preview.show_snap_lines:     # (the lines it settled on)
            p.setPen(QPen(hexa_colour(self.preview.marks.get("guide", GUIDE)), 1))
            seen = QRectF(self.preview.rect())
            for axis, v in d["guides"]:
                a = self.to_widget(v, 0) if axis == "x" else self.to_widget(0, v)
                if axis == "x":
                    p.drawLine(QPointF(round(a.x()) + 0.5, seen.top()), QPointF(round(a.x()) + 0.5, seen.bottom()))
                else:
                    p.drawLine(QPointF(seen.left(), round(a.y()) + 0.5), QPointF(seen.right(), round(a.y()) + 0.5))
        if d and d.get("rect") is not None and d["moved"]:
            k = self.scale()
            for i, (x, y, w, h) in enumerate(d.get("rects") or [d["rect"]]):
                a = self.to_widget(x, y)
                r = QRectF(a.x(), a.y(), w * k, h * k)
                p.setPen(QPen(QColor(SELECT), 1, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)
                if i == 0:
                    p.setPen(QColor(SELECT))
                    p.drawText(QPointF(r.x(), r.bottom() + fm.ascent() + 4), f"{round(w)} × {round(h)}")

    # -- settling (吸附) of the artboard tool, the slice tool and a moved artboard on the page's artboards ------------------
    def _page_targets(self, skip=()):
        """([x], [y]) page px of the artboards' edges and middles (not those of skip) - none when 吸附到物件 is off."""
        if not self.preview.snap_objects:
            return [], []
        xs, ys = [], []
        for kid in self.session.boards():
            if kid in skip:
                continue
            x, y, w, h = document.rect_of(self.root, kid)
            xs += [x, x + w / 2, x + w]
            ys += [y, y + h / 2, y + h]
        return xs, ys

    def _tol(self):
        return self.preview.snap_px / max(1e-6, self.scale())          # (screen px -> page px)

    def snap_point(self, x, y, skip=()):
        """(x, y, guides): page point x, y on the nearest artboard line within reach (guides: [("x" | "y", page px)])."""
        xs, ys = self._page_targets(skip)
        tol, guides = self._tol(), []
        bx = min(xs, key=lambda v: abs(v - x), default=None)
        if bx is not None and abs(bx - x) <= tol:
            x = bx
            guides.append(("x", bx))
        by = min(ys, key=lambda v: abs(v - y), default=None)
        if by is not None and abs(by - y) <= tol:
            y = by
            guides.append(("y", by))
        return x, y, guides

    def snap_rect(self, rect, skip, dx, dy):
        """(dx, dy, guides): a move by dx, dy of the artboard at rect (x, y, w, h: where it is moved to) changed so that its
        left / middle / right and top / middle / bottom settle on the other artboards' lines within reach."""
        xs, ys = self._page_targets(skip)
        x, y, w, h = rect
        tol, guides = self._tol(), []
        for axis, cands, targets in (("x", (x, x + w / 2, x + w), xs), ("y", (y, y + h / 2, y + h), ys)):
            best = None
            for c in cands:
                for t in targets:
                    if abs(t - c) <= tol and (best is None or abs(t - c) < abs(best[0])):
                        best = (t - c, t)
            if best is not None:
                if axis == "x":
                    dx += best[0]
                else:
                    dy += best[0]
                guides.append((axis, best[1]))
        return dx, dy, guides

    def slice_rect(self, kid, sl):
        """Where slice sl of artboard kid is on the widget."""
        x, y = document.origin(self.root, kid)
        k = self.scale()
        a = self.to_widget(x + sl["x"], y + sl["y"])
        return QRectF(a.x(), a.y(), sl["w"] * k, sl["h"] * k)

    def slice_label(self, kid, sl):
        """Where a slice's name is written: just inside its top left corner."""
        fm = QFontMetricsF(self.preview.font())
        r = self.slice_rect(kid, sl)
        return QRectF(r.x() + 2, r.y() + 2, min(fm.horizontalAdvance(sl.get("name", "")) + 8, max(0.0, r.width() - 4)), fm.height() + 2)

    def slice_at(self, pos):
        """(artboard id, slice id) of the slice whose name is under widget point pos (the top one), or None."""
        if not self.show_slices:
            return None
        for kid, sl in reversed(document.slices_of_page(self.root, self.session.page)):
            r = self.slice_label(kid, sl)
            if r.width() >= 10 and r.contains(QPointF(pos)):
                return kid, sl["id"]
        return None

    def paint_slices(self, p):
        seen = QRectF(self.preview.rect())
        fm = QFontMetricsF(p.font())
        for kid, sl in document.slices_of_page(self.root, self.session.page):
            r = self.slice_rect(kid, sl)
            if not r.intersects(seen):
                continue
            on = self.picked_slice == (kid, sl["id"])
            col = QColor(SELECT) if on else QColor("#8a8a8a")
            p.setPen(QPen(col, 1.5 if on else 1, Qt.DashLine))
            p.setBrush(QColor(76, 141, 255, 28) if on else Qt.NoBrush)
            p.drawRect(r)
            lab = self.slice_label(kid, sl)
            if lab.width() >= 10:
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRect(lab)
                p.setPen(QColor("#ffffff"))
                p.drawText(lab.adjusted(4, 0, -2, 0), Qt.AlignLeft | Qt.AlignVCenter,
                           fm.elidedText(sl.get("name", ""), Qt.ElideRight, lab.width() - 6))
        p.setBrush(Qt.NoBrush)

    def grid_snap(self):
        """([x], [y]) canvas px of the open artboard's layout grids (Preview.extra_snap), or None."""
        s = self.session
        if not self.show_grids or s.on_pasteboard():
            return None
        return document.grid_lines(s.level())

    def paint_grids(self, p):
        """佈局指南: every artboard's visible layout grids in view, over its layers (bands of columns / rows, a square grid's lines)."""
        seen = QRectF(self.preview.rect())
        k = self.scale()
        for kid in self.session.boards():
            lvl = self.root["compounds"][kid]
            gs = [g for g in document.grids(lvl) if g.get("visible", True)]
            if not gs:
                continue
            r = self.board_rect(kid)
            if not r.intersects(seen):
                continue
            p.save()
            p.setClipRect(r.intersected(seen))
            for g in gs:
                col = hexa_colour(g.get("color") or document.GRID_COLOURS[g["type"]])
                if g["type"] == "grid":
                    step = float(g.get("size", 0) or 0) * k
                    if step < 4:                                 # (too fine to see: not drawn)
                        continue
                    line = QColor(col)
                    line.setAlpha(min(255, col.alpha() * 2 + 20))
                    p.setPen(QPen(line, 1))
                    x = r.left()
                    while x <= r.right() + 0.5:
                        if seen.left() - 1 <= x <= seen.right() + 1:
                            p.drawLine(QPointF(round(x) + 0.5, r.top()), QPointF(round(x) + 0.5, r.bottom()))
                        x += step
                    y = r.top()
                    while y <= r.bottom() + 0.5:
                        if seen.top() - 1 <= y <= seen.bottom() + 1:
                            p.drawLine(QPointF(r.left(), round(y) + 0.5), QPointF(r.right(), round(y) + 0.5))
                        y += step
                    continue
                cols = g["type"] == "columns"
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                for a, b in document.grid_bands(g, lvl["width"] if cols else lvl["height"]):
                    if cols:
                        p.drawRect(QRectF(r.left() + a * k, r.top(), (b - a) * k, r.height()))
                    else:
                        p.drawRect(QRectF(r.left(), r.top() + a * k, r.width(), (b - a) * k))
            p.restore()

    # -- the mouse: the open level follows the click; the artboards' labels and handles; the artboard tool ------------
    def tool(self):
        return self.tools.tool if self.tools is not None else "select"

    def eventFilter(self, pv, e):
        if pv is not self.preview:
            return False
        t = e.type()
        if t == QEvent.Resize:
            QTimer.singleShot(0, lambda: self.preview is not None and (self._limits(), self._view_moved()))
            return False
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            return e.button() == Qt.LeftButton and self._press(e, t == QEvent.MouseButtonDblClick)
        if t in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop) and e.mimeData().hasFormat(comppanel.MIME):
            e.acceptProposedAction()
            if t == QEvent.Drop:
                x, y = self.to_page(e.position())
                self.componentDropped.emit(bytes(e.mimeData().data(comppanel.MIME)).decode(), x, y)
            return True
        if t == QEvent.MouseMove:
            return self._move(e)
        if t == QEvent.MouseButtonRelease and e.button() == Qt.LeftButton:
            if self.drag is not None:
                self._release(e)
                return True
            eat, self._eat_release = self._eat_release, False
            return eat
        return False

    def cancel_drag(self):
        """Esc: the artboard being moved, sized or dragged out stays as it was. Whether there was one."""
        d, self.drag = self.drag, None
        if d is not None:
            self.preview.update()
        return d is not None

    def _press(self, e, double):
        s, pv = self.session, self.preview
        pos = e.position()
        if not pv.show_guides:                                 # (預覽: nothing is picked, moved or opened here; the view
            return False                                       #  still moves - the Preview's own, which picks nothing either)
        if self._shown == self._shown_now():
            self._read_view()
        if self.tool() == "artboard":
            x, y = self.to_page(pos)
            if not e.modifiers() & Qt.ControlModifier:             # (where it starts settles on the other artboards' lines too)
                x, y, _g = self.snap_point(x, y)
            self.drag = {"kind": "new", "from": (x, y), "at": pos, "moved": False, "rect": None}
            return True
        if self.tool() == "slice":
            x, y = self.to_page(pos)
            if not e.modifiers() & Qt.ControlModifier:
                x, y, _g = self.snap_point(x, y)
            self.drag = {"kind": "slice", "from": (x, y), "at": pos, "moved": False, "rect": None}
            return True
        if self.tool() == "select" and pv.shape_tool is None and pv.pen is None and pv.text_box is None:
            hit = self.slice_at(pos)
            if hit is not None:
                self._eat_release = True
                self.slicePicked.emit(*hit)
                return True
            if self.picked_slice is not None:                # (a click anywhere else: the slice is not picked any more)
                self.slicePicked.emit("", "")
        if self.tool() in ("image", "eyedropper"):
            self._eat_release = True
            self.toolClicked.emit(self.tool(), QPointF(pos))
            return True
        if self.tool() != "select" or pv.shape_tool is not None or pv.pen is not None or pv.pencil is not None or pv.text_box is not None \
                or (pv.drag and pv.drag.get("modal")):
            return False
        side = self.handle_at(pos)
        if side is not None:
            self.drag = {"kind": "size", "side": side, "at": pos, "moved": False, "kid": s.kid, "rect": None,
                         "was": document.rect_of(self.root, s.kid)}
            return True
        kid = self.label_at(pos)
        if kid is not None:
            if e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.MetaModifier) and s.artboard_selected:
                s.select_artboard(kid, add=True)                 # (Shift / Ctrl: picked with the others, or not any more)
                self._eat_release = True
                return True
            picked = s.picked_boards()
            kids = [kid] + [k for k in picked if k != kid] if kid in picked and len(picked) > 1 else [kid]
            if len(kids) == 1:
                s.select_artboard(kid)
            if double:
                self._eat_release = True
                self.rename(kid)
            else:                                                # (several picked: they move together; a click alone picks it)
                self.drag = {"kind": "move", "at": pos, "moved": False, "kid": kid, "kids": kids, "rect": None,
                             "was": document.rect_of(self.root, kid),
                             "all_was": [document.rect_of(self.root, k) for k in kids]}
            return True
        if pv.view and pv._on_handle(pos):                     # (a handle of what is selected: it is in the open level)
            return False
        if s.artboard_selected:
            s.select(())
        kid = self.level_at(pos)
        if kid is not None and kid != s.kid:
            s.set_level(kid)
        if double and self._open_instance(pos):              # (an instance: its component opened, to be edited)
            self._eat_release = True
            return True
        return False

    def _open_instance(self, pos):
        """A double-click on an instance of a component in the open level (not inside a group) opens that component."""
        s = self.session
        x, y = self.to_page(pos)
        bx, by = s.origin()
        hit = next((b for b in document.boxes(s.level(), s.frame_us) if not b.locked and b.contains(x - bx, y - by)), None)
        if hit is None or hit.clip.get("type") != "compound" or not document.is_component(self.root, hit.clip.get("compound_id")):
            return False
        return s.edit_component(hit.clip["compound_id"])

    def _move(self, e):
        pv = self.preview
        pos = e.position()
        d = self.drag
        if d is None:
            if e.buttons() != Qt.NoButton or self.tool() != "select" or pv.shape_tool is not None or pv.pen is not None or pv.pencil is not None:
                return False
            side = self.handle_at(pos)
            if side is not None:
                pv.setCursor(SIDES[side])
                return True
            if self.label_at(pos) is not None:
                pv.setCursor(Qt.ArrowCursor)
                return True
            return False
        if not d["moved"] and (pos - d["at"]).manhattanLength() < DRAG_PX:
            return True
        d["moved"] = True
        x, y = self.to_page(pos)
        free = bool(e.modifiers() & Qt.ControlModifier)          # (Ctrl: no settling, as a layer's drag)
        d["guides"] = []
        if d["kind"] in ("new", "slice"):
            x0, y0 = d["from"]
            if not free:                                         # (the corner dragged settles on the artboards' edges and middles)
                x, y, d["guides"] = self.snap_point(x, y)
            d["rect"] = (round(min(x0, x)), round(min(y0, y)), round(abs(x - x0)), round(abs(y - y0)))
        else:
            k = self.scale()
            dx, dy = (pos.x() - d["at"].x()) / k, (pos.y() - d["at"].y()) / k
            bx, by, w, h = d["was"]
            if d["kind"] == "move":
                across = abs(dx) >= abs(dy) if e.modifiers() & Qt.ShiftModifier else None      # (Shift: one direction only, as a layer's drag)
                if across is not None:
                    dx, dy = (dx, 0) if across else (0, dy)
                if not free:                                     # (its edges and middle settle on the other artboards')
                    dx, dy, d["guides"] = self.snap_rect((bx + dx, by + dy, w, h), d.get("kids") or [d["kid"]], dx, dy)
                if across is not None:
                    dx, dy = (dx, 0) if across else (0, dy)
                d["rect"] = (round(bx + dx), round(by + dy), w, h)
                d["rects"] = [(round(x0 + dx), round(y0 + dy), w0, h0) for x0, y0, w0, h0 in d.get("all_was") or [d["was"]]]
            else:
                sx, sy = d["side"]
                l, t, r, b = bx, by, bx + w, by + h
                if sx < 0:
                    l = min(r - 1, l + dx)
                elif sx > 0:
                    r = max(l + 1, r + dx)
                if sy < 0:
                    t = min(b - 1, t + dy)
                elif sy > 0:
                    b = max(t + 1, b + dy)
                if e.modifiers() & Qt.ShiftModifier and sx and sy:      # (Shift on a corner: its proportions)
                    f = max((r - l) / w, (b - t) / h)
                    nw, nh = w * f, h * f
                    l, r = (r - nw, r) if sx < 0 else (l, l + nw)
                    t, b = (b - nh, b) if sy < 0 else (t, t + nh)
                d["rect"] = (round(l), round(t), max(1, round(r - l)), max(1, round(b - t)))
        pv.update()
        return True

    def _release(self, e):
        d, self.drag = self.drag, None
        s = self.session
        rect = d.get("rect")
        if d["kind"] == "move" and not d["moved"] and len(d.get("kids") or ()) > 1:
            s.select_artboard(d["kid"])                          # (a click on one of several picked: it alone)
        if d["moved"] and rect is not None:
            x, y, w, h = rect
            if d["kind"] == "slice":
                if w >= 1 and h >= 1:
                    self.sliceDrawn.emit(x, y, w, h)
            elif d["kind"] == "new":
                if w >= ARTBOARD_MIN and h >= ARTBOARD_MIN:
                    s.add_artboard((w, h), (x, y))
                    if self.tools is not None:
                        self.tools.set("select")
            elif d["kind"] == "move":
                kids = d.get("kids") or [d["kid"]]
                if len(kids) > 1:
                    s.move_artboards([(k, r[0], r[1]) for k, r in zip(kids, d["rects"])])
                else:
                    s.move_artboard(d["kid"], x, y)
            elif rect != d["was"]:
                s.resize_artboard(d["kid"], (w, h), (x, y))
        self.preview.update()

    # -- an artboard's name typed in over it -------------------------------------------------------------
    def rename(self, kid):
        """The field over artboard kid's name: Enter or a click elsewhere keeps what was typed, Esc does not."""
        self.end_rename(False)
        ed = QLineEdit(self.root["compounds"][kid].get("name", ""), self.preview)
        ed.setObjectName("artboard_name")
        ed.setStyleSheet(theme.sheet("QLineEdit { background: @raised; color: @text; border: 1px solid @border; border-radius: 0; padding: 0 2px; }"))
        ed.kid = kid
        self.editor = ed
        ed.installEventFilter(_EscKey(self, ed))
        ed.editingFinished.connect(lambda: self.end_rename(True))
        self._place_editor()
        ed.show()
        ed.selectAll()
        ed.setFocus()
        self.preview.update()
        return ed

    def _place_editor(self):
        ed = self.editor
        if ed is None:
            return
        r = self.label_rect(ed.kid)
        ed.setGeometry(round(r.x()), round(r.y()) - 3, max(140, round(self.board_rect(ed.kid).width() / 2)), round(r.height()) + 6)

    def end_rename(self, keep):
        ed, self.editor = self.editor, None
        if ed is None:
            return
        name, kid = ed.text(), ed.kid
        ed.blockSignals(True)
        ed.hide()
        ed.deleteLater()
        if keep and kid in self.root.get("compounds", {}):
            self.session.rename_artboard(kid, name)
        if self.preview is not None:
            self.preview.update()

    # -- drags and typed words: one edit; the layers it moves go to the artboard (or the pasteboard) they then lie on -----
    def _apply(self, label, fn, merge=None):
        s = self.session
        ids = [c["id"] for c in edit.layers(s.level()) if c["id"] in s.selection.ids]
        out = s.apply(label, fn, merge=merge, rehome=None if merge else ids)
        if s.live:
            s.set_live(None)
        return out
