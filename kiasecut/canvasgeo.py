"""The canvas geometry (畫布幾何) the canvas interaction works with, without any widget (core: QtCore / QtGui only).

Moved out of ui/preview.py (which imports every name back): a clip's box on the canvas (Box: its corners, handles,
anchor and pivot, the transform `xf()` / `cxf()` from its local space), the canvas and a layer as frames
(CanvasFrame, LayerFrame), a group as one box (GroupBox, group_xf), editing through transformed groups and path
booleans (`lift()` / `unlift()`: a box seen through its groups' transforms; `inner_xf`), what a drag snaps to
(snap_others, gap_snaps, snap_angle), a mask's outline and handles (MaskGeo), and the sizes a clip / a text has on
the canvas (base_size, disp_size, text_frame, text_node). Any app's canvas can use them; KiaseCut's Preview does.
"""
import copy
import json
import bisect
import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QTransform

from . import autolayout, camera, components, curves, edit, fonts, layoutrun, masks, nodegraph, project, render, textlayout, textvars

ROT_PX = 34                   # rotation handle distance from the outline
ANGLE_SNAP = 3.0              # degrees within which rotation settles on a right angle

_text_sizes = {}


def text_frame(spec, canvas_h):
    """The frame of a text node (w, h) in canvas px: its 文字框, else what the words take up without the drawing's margin
    (textlayout.frame_size) - the box its 錨點 is measured in, so ±0.5 is the frame's edge."""
    key = json.dumps(["frame", spec, canvas_h, fonts.map_key()], sort_keys=True, default=str)
    if key not in _text_sizes:
        _text_sizes[key] = textlayout.frame_size(spec, canvas_h)
    return _text_sizes[key]


def base_size(c, W, H, t):
    """On-canvas size of clip c at scale 1."""
    if c["type"] == "text":
        spec = textvars.clip_spec(c, t, render.TEXT_FIELDS)
        return textlayout.box_size(spec, H)
    if c["type"] == "compound":
        comp = c["compound"]
        w, h = comp["width"], comp["height"]
        own = c.get("params") or {}
        if components.VARIANT in own or layoutrun.component_runs(c) or own and (comp.get("auto_layout") or autolayout.has(comp["tracks"])):
            got = components.content(c, t)               # (the variant it shows, 自動排版 making it bigger: as it is drawn)
            if got is not None:
                fw0, fh0 = got.get("fit_as") or (got["width"], got["height"])
                k = min(W / fw0, H / fh0)
                return got["width"] * k, got["height"] * k
    elif c.get("asset") or c.get("media", {}).get("width"):       # (a shape 0 wide is 0, not the canvas)
        return project.picture_size(c, W, H, t=t)
    else:
        w, h = W, H
    k = min(W / w, H / h)
    return w * k, h * k


def disp_size(c, W, H, t, box):
    """On-canvas size at scale 1 of what clip c's mask and effect ranges are placed in: its box (base_size), but a text
    without a 文字框 places them in its drawn picture, margin included."""
    if c["type"] != "text":
        return box
    return textlayout.picture_size(textvars.clip_spec(c, t, render.TEXT_FIELDS), H)


def text_node(clip, group, t):
    """(effect id, node id, node, text spec at t) of the text node that source group "fxsrc:<effect id>:<node id>" of
    clip edits, else None."""
    if not group.startswith("fxsrc:"):
        return None
    eid, _, nid = group[6:].partition(":")
    try:
        e = edit.holder(clip, "fxmix:" + eid)
    except (edit.EditError, KeyError):
        return None
    graph = e.get("graph") or {}
    node = (graph.get("nodes") or {}).get(nid)
    if node is None or not nodegraph.is_text(node):
        return None
    src = (e.get("sources") or {}).get(nid) or {}
    spec = textvars.spec_at(nodegraph.text_of(node, nid, e.get("params") or {}, t, nodegraph.binds(graph, e.get("params")), src, graph), t,
                            render.TEXT_FIELDS)
    return eid, nid, node, spec


class Box:
    """A clip's outline on the canvas at one time (canvas px, y down).

    A clip inside groups is measured in its group's canvas (cx, cy, w, h, rot, xf(), handles()...: what its values are
    in). A lifted box (lift(): a selected clip of a group, the preview's own copy) also knows pxf, the groups' transforms
    from that canvas to the preview's: its corners(), extents() and contains() are on the preview's canvas, so it is
    picked, snapped and outlined where it shows; cmap() takes one of its own points there.

    Its frame - outline(), handles(), rot_handle() - is its picture's: fw x fh px, its middle (mx, my) px from (cx, cy), along its own
    axes as it is turned. A group's picture is the whole canvas: its frame is round what is in it (GroupBox)."""
    mx = my = 0.0
    empty = False                       # (a group that shows nothing now: it has no frame)
    locked = followed = False           # (set by the preview's boxes(); a Box made elsewhere - moved(), a nested find - is neither)
    lifted = False                      # (a copy of a box inside groups, on the preview's canvas: lift())
    pxf = None                          # (its group's canvas -> the preview's: the groups' transforms; None: the same)
    kf = 1.0                            # (how many preview px one px of its group's canvas is, about)

    def __init__(self, c, W, H, t, shift=(0.0, 0.0)):
        if c["type"] == "text" and textvars.viewing() is None:       # (made for the editor: round the words its preview shows)
            with textvars.viewing_as(True):
                return self.__init__(c, W, H, t, shift)
        tf = project.placed_tf(c, t, W, H)                  # (中心點 / 錨點 in half-canvas units)
        v = lambda k, d: curves.value(tf.get(k, d), t)
        self.bw, self.bh = base_size(c, W, H, t)
        self.dw, self.dh = disp_size(c, W, H, t, (self.bw, self.bh))    # (what its mask and effects are placed in)
        # what the values dragged out of this box are in, per half-canvas unit: a text clip's box (project.own_pivot)
        self.unit = (self.bw / (W / 2) or 1.0, self.bh / (H / 2) or 1.0) if c["type"] == "text" else (1.0, 1.0)
        self.s = v("scale", 1.0)
        self.sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
        self.clip = c
        self.t = t
        self.W, self.H = W, H
        self.ox, self.oy = shift                # (canvas px: 中心點跟隨最下層物件 moves its clips)
        self.pdx, self.pdy = project.pivot_shift(tf, t, W, H)     # (中心點: turned about its pivot)
        self.pivot = (v("pivot_x", 0.0), v("pivot_y", 0.0))
        self.anchor = (v("anchor_x", 0.0), v("anchor_y", 0.0))      # (錨點: what x / y place)
        self.pos = (W / 2 + v("x", 0.0) * W / 2 + self.ox, H / 2 - v("y", 0.0) * H / 2 + self.oy)
        self.cx = W / 2 + v("x", 0.0) * W / 2 + self.ox + self.pdx
        self.cy = H / 2 - v("y", 0.0) * H / 2 + self.oy + self.pdy
        self.w, self.h = self.bw * abs(self.s), self.bh * abs(self.sy)
        self.fw, self.fh = self.w, self.h
        self.deg = v("rotation", 0.0)
        self.rot = math.radians(self.deg)
        self.flip = (-1 if curves.on(tf.get("flip_h"), t) else 1, -1 if curves.on(tf.get("flip_v"), t) else 1)

    def x_at(self, cx, pdx=None):
        """The x value that puts its centre at canvas px cx (pdx: its pivot's shift then,
        when not this box's, project.pivot_shift)."""
        return round((cx - self.ox - (self.pdx if pdx is None else pdx) - self.W / 2) / (self.W / 2), 5)

    def y_at(self, cy, pdy=None):
        return round((self.H / 2 - (cy - self.oy - (self.pdy if pdy is None else pdy))) / (self.H / 2), 5)

    def anchor_to(self, gx, gy):
        """{anchor_x, anchor_y, x, y} that move the anchor (錨點) to the clip's own edge / corner / centre (gx, gy: -1 / 0 / 1 along
        its own x / y, y down) and change x / y to match, so the clip itself stays where it is."""
        g = self.xf().map(QPointF(gx * self.bw / 2, gy * self.bh / 2))
        c0x = self.pos[0] - self.anchor[0] * self.W / 2              # (its centre before the pivot swings it)
        c0y = self.pos[1] + self.anchor[1] * self.H / 2
        return {"anchor_x": round((g.x() - c0x) / (self.W / 2) / self.unit[0], 5),
                "anchor_y": round(-(g.y() - c0y) / (self.H / 2) / self.unit[1], 5),
                "x": round((g.x() - self.ox - self.W / 2) / (self.W / 2), 5), "y": round((self.H / 2 - (g.y() - self.oy)) / (self.H / 2), 5)}

    def pivot_local(self):
        """Its pivot (中心點) in its own frame (centre origin, unscaled, y down, canvas px)."""
        return QPointF(self.pivot[0] * self.W / 2, -self.pivot[1] * self.H / 2)

    def anchor_pt(self):
        """Canvas point 位置 (x / y) puts the anchor (錨點) at."""
        return QPointF(*self.pos)

    def pivot_pt(self):
        """Canvas point of its pivot: what it turns and scales about."""
        return self.xf().map(self.pivot_local())

    def xf(self, dx=0.0, dy=0.0):
        """Clip-local (centre origin, unscaled, y down) -> canvas, as the renderer draws."""
        return QTransform().translate(self.cx + dx, self.cy + dy).rotate(self.deg) \
            .scale(self.s * self.flip[0], self.sy * self.flip[1])

    def corners(self, dx=0.0, dy=0.0):
        c, s = math.cos(self.rot), math.sin(self.rot)
        out = []
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = sx * self.w / 2, sy * self.h / 2
            out.append(QPointF(self.cx + dx + x * c - y * s, self.cy + dy + x * s + y * c))
        return [self.cmap(q) for q in out] if self.pxf is not None else out

    def outline(self):
        """The corners of its frame, turned as it is, on the preview's canvas."""
        return self.corners()

    def frame_middle(self, kx=1.0, ky=1.0):
        """The middle of its frame - scaled kx x ky more about (cx, cy) - in the canvas its values are in."""
        c, s, x, y = math.cos(self.rot), math.sin(self.rot), self.mx * kx, self.my * ky
        return QPointF(self.cx + x * c - y * s, self.cy + x * s + y * c)

    def frame(self):
        """(left, top, width, height) of its frame there, turned back upright about its middle."""
        m = self.frame_middle()
        return m.x() - self.fw / 2, m.y() - self.fh / 2, self.fw, self.fh

    def sized(self, kx, ky):
        """{x, y} that leave the middle of its frame where it is when it is scaled kx x ky more."""
        d = self.frame_middle() - self.frame_middle(kx, ky)
        dx, dy = project.pivot_shift(project.placed_tf(self.clip, self.t, self.W, self.H), self.t, self.W, self.H,
                                     scale=self.s * kx, scale_y=self.sy * ky)
        return {"x": self.x_at(self.cx + d.x(), dx), "y": self.y_at(self.cy + d.y(), dy)}

    def spot(self, gx, gy):
        """The corner / edge middle / middle (gx, gy: -1 / 0 / 1) of what is framed, in its own frame (centre origin, unscaled, y down)."""
        return QPointF(gx * self.bw / 2, gy * self.bh / 2)

    def pivot_moved(self, reach):
        """Whether its pivot is anywhere else than where one begins, the middle. reach: how far from it a press takes it, px."""
        return any(abs(v) > 1e-9 for v in self.pivot)

    def scales_about(self):
        """The point an Alt scale is measured from, px from (cx, cy) along its own axes as it is turned."""
        return 0.0, 0.0

    def cmap(self, pt):
        """A point of its group's canvas on the preview's (itself when it is in no moved, scaled or turned group)."""
        return self.pxf.map(pt) if self.pxf is not None else pt

    def cxf(self):
        """xf() onto the preview's canvas: its own frame (centre origin, clip px) through its groups' transforms (pxf)."""
        return self.xf() * self.pxf if self.pxf is not None else self.xf()

    def lmap(self, x, y):
        """A point of the preview's canvas in its group's: (x, y)."""
        if self.pxf is None:
            return x, y
        inv, _ = self.pxf.inverted()
        q = inv.map(QPointF(x, y))
        return q.x(), q.y()

    def local_k(self, k):
        """k (canvas px per screen px) in its group's canvas."""
        return k / self.kf

    def local_delta(self, dx, dy):
        """A move of dx, dy on the preview's canvas in its group's canvas."""
        if self.pxf is None:
            return dx, dy
        inv, _ = self.pxf.inverted()
        q = inv.map(QPointF(dx, dy)) - inv.map(QPointF(0.0, 0.0))
        return q.x(), q.y()

    def shift_vals(self, dx, dy, axis=None):
        """{x, y} that move it by dx, dy on the preview's canvas (axis "x" / "y": only that value, unless its groups turn
        it, when a move along one of the preview's axes changes both)."""
        ldx, ldy = self.local_delta(dx, dy)
        xs = self.pxf is None or (abs(self.pxf.m12()) < 1e-9 and abs(self.pxf.m21()) < 1e-9)
        if axis == "x" and xs:
            return {"x": self.x_at(self.cx + ldx)}
        if axis == "y" and xs:
            return {"y": self.y_at(self.cy + ldy)}
        return {"x": self.x_at(self.cx + ldx), "y": self.y_at(self.cy + ldy)}

    def handles(self):
        """(sx, sy, canvas point) of the scale handles: the corners, then the edge middles
        (sx, sy: -1 / 0 / 1 along the clip's own x / y, y down)."""
        c, s = math.cos(self.rot), math.sin(self.rot)
        out = []
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1), (0, -1), (1, 0), (0, 1), (-1, 0)):
            x, y = self.mx + sx * self.fw / 2, self.my + sy * self.fh / 2
            out.append((sx, sy, QPointF(self.cx + x * c - y * s, self.cy + x * s + y * c)))
        return out

    def to_local(self, pt):
        """A canvas point in the clip's own frame (centre origin, unrotated, canvas px)."""
        c, s = math.cos(-self.rot), math.sin(-self.rot)
        dx, dy = pt.x() - self.cx, pt.y() - self.cy
        return dx * c - dy * s, dx * s + dy * c

    def contains(self, x, y):
        x, y = self.lmap(x, y)
        c, s = math.cos(-self.rot), math.sin(-self.rot)
        lx, ly = (x - self.cx) * c - (y - self.cy) * s, (x - self.cx) * s + (y - self.cy) * c
        return abs(lx) <= self.w / 2 and abs(ly) <= self.h / 2

    def extents(self):
        """Axis-aligned (left, right, top, bottom) of the rotated outline."""
        pts = self.corners()
        xs, ys = [p.x() for p in pts], [p.y() for p in pts]
        return min(xs), max(xs), min(ys), max(ys)

    def moved(self, c):
        """This box for c: its clip with the values being dragged."""
        out = Box(c, self.W, self.H, self.t, (self.ox, self.oy))
        out.locked, out.followed = self.locked, self.followed
        out.lifted, out.pxf, out.kf = self.lifted, self.pxf, self.kf
        return out

    def rot_handle(self, k):
        """Canvas point of the rotation handle (above the top edge; k = canvas px per screen px)."""
        up = QPointF(math.sin(self.rot), -math.cos(self.rot))
        return self.frame_middle() + up * (self.fh / 2 + ROT_PX * k)


class CanvasFrame:
    """A stand-in for a Box whose handles are over the whole picture (a 相機 object's: they work on what the camera sees, not on the clip's
    small frame): the canvas, its middle the origin of the handles' places."""

    def __init__(self, box):
        self.clip, self.t, self.locked = box.clip, box.t, box.locked
        self.bw, self.bh, self.W, self.H = box.W, box.H, box.W, box.H
        self.dw, self.dh = box.W, box.H

    def xf(self):
        return QTransform.fromTranslate(self.W / 2.0, self.H / 2.0)


class LayerFrame:
    """The frame of the layer a component instance's image parameter sets (the first it is
    bound to), on the canvas: a stand-in for the instance's Box that MaskGeo edits the
    picture's placement (components.PLACE) in. Its time is the instance's (the placement's
    keyframes are the instance's); None when that layer is not shown now."""

    def __new__(cls, box, pid):
        c = box.clip
        comp = components.of_clip(c)
        p = components.param(comp, pid) if comp else None
        cid = next((k for k, prop in (p or {}).get("binds") or [] if prop == "source"), None)
        if cid is None:
            return None
        content = components.content(c, box.t)
        cw, ch = content["width"], content["height"]
        inner = 0 if project.is_static(c) else project.source_time(c, box.t)
        to_inst = QTransform().translate(-cw / 2, -ch / 2) * QTransform.fromScale(box.bw / cw, box.bh / ch)

        def find(tracks, t, xf):
            for tr in tracks:
                for k in tr["clips"]:
                    lt = t - k["start_us"]
                    if not 0 <= lt < k["duration_us"]:
                        continue
                    if k["id"] == cid:
                        return Box(k, cw, ch, lt), xf
                    if project.is_group(k):
                        hit = find(layoutrun.shown(k, cw, ch, project.source_time(k, lt), textvars.rate()), project.source_time(k, lt), group_xf(k, cw, ch, lt) * xf)
                        if hit:
                            return hit
            return None
        hit = find(content["tracks"], inner, QTransform())
        if hit is None:
            return None
        self = super().__new__(cls)
        layer, gxf = hit
        self.inst, self.pid, self.clip, self.t = box, pid, c, box.t
        self.W, self.H = box.W, box.H
        self.bw, self.bh = layer.bw, layer.bh
        self.dw, self.dh = layer.dw, layer.dh
        self._xf = layer.xf() * gxf * to_inst * box.xf()
        self.s = math.hypot(self._xf.m11(), self._xf.m12()) or 1e-6      # (canvas px per frame px)
        self.sy = math.hypot(self._xf.m21(), self._xf.m22()) or 1e-6
        o = self._xf.map(QPointF(0, 0))
        self.cx, self.cy = o.x(), o.y()
        return self

    def xf(self):
        return self._xf

    def corners(self):
        return [self._xf.map(QPointF(x * self.bw / 2, y * self.bh / 2)) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]

    def moved(self, c):
        return LayerFrame(self.inst.moved(c), self.pid)


def group_xf(g, W, H, t):
    """A group's transform at group time t: its canvas -> the level's (about the centre)."""
    return QTransform().translate(-W / 2, -H / 2) * render.clip_world(g, t, W, H)


def is_identity(xf):
    return xf.isIdentity() or all(abs(a - b) < 1e-9 for a, b in zip(
        (xf.m11(), xf.m12(), xf.m21(), xf.m22(), xf.dx(), xf.dy()), (1, 0, 0, 1, 0, 0)))


def lift(b, xf):
    """A copy of box b (of a clip inside groups) on the preview's canvas: xf takes its group's canvas there (the groups'
    transforms, innermost first). Its values are still worked out in its group's canvas (Box)."""
    out = copy.copy(b)
    out.lifted = True
    out.pxf = None if xf is None or is_identity(xf) else QTransform(xf)
    out.kf = (math.sqrt(abs(xf.m11() * xf.m22() - xf.m12() * xf.m21())) or 1e-6) if out.pxf is not None else 1.0
    return out


def unlift(b):
    """Box b in its group's canvas only (what a handle drag works in); kf stays, for the size of its handles there."""
    if b is None or b.pxf is None:
        return b
    out = copy.copy(b)
    out.pxf = None
    return out


def inner_xf(g, xf):
    """The transform of group box g's clips to the preview's canvas, g's own level going there by xf (None: the same)."""
    return g.gxf * xf if xf is not None else QTransform(g.gxf)


class GroupBox(Box):
    """A group on the canvas: the box around its clips' outlines (kids: their Boxes, in the
    group's canvas) mapped through its transform; cx / cy stay its position, so dragging it
    moves the group. corners() / extents() are the upright box round them, its frame (outline(), handles()) is
    turned with it: inner, (left, right, top, bottom) of its clips in its own canvas."""
    group = True

    def __init__(self, c, W, H, t, kids, shift=(0.0, 0.0)):
        super().__init__(c, W, H, t, shift)
        self.kids = kids
        self.gxf = group_xf(c, W, H, t) * QTransform.fromTranslate(*shift)
        own = [q for b in kids if not b.empty for q in b.corners()]        # (a group of sounds in it takes no room)
        self.empty = not own
        pts = [self.gxf.map(q) for q in own] or [QPointF(self.cx, self.cy)]
        xs, ys = [q.x() for q in pts], [q.y() for q in pts]
        self._box = (min(xs), max(xs), min(ys), max(ys))
        xs, ys = [q.x() for q in own] or [W / 2], [q.y() for q in own] or [H / 2]
        self.inner = l, r, top, bot = min(xs), max(xs), min(ys), max(ys)
        self.mx, self.my = ((l + r) / 2 - W / 2) * self.s * self.flip[0], ((top + bot) / 2 - H / 2) * self.sy * self.flip[1]
        self.fw, self.fh = (r - l) * abs(self.s), (bot - top) * abs(self.sy)

    def moved(self, c):
        """(Its clips stay where they are in it: only the group's own transform changes.)"""
        out = GroupBox(c, self.W, self.H, self.t, self.kids, (self.ox, self.oy))
        out.locked, out.followed = self.locked, self.followed
        out.lifted, out.pxf, out.kf = self.lifted, self.pxf, self.kf
        return out

    def corners(self, dx=0.0, dy=0.0):
        l, r, t, b = self._box
        out = [QPointF(l + dx, t + dy), QPointF(r + dx, t + dy), QPointF(r + dx, b + dy), QPointF(l + dx, b + dy)]
        return [self.cmap(q) for q in out] if self.pxf is not None else out

    def extents(self):
        if self.pxf is None:
            return self._box
        pts = self.corners()
        xs, ys = [p.x() for p in pts], [p.y() for p in pts]
        return min(xs), max(xs), min(ys), max(ys)

    def outline(self):
        by = {(sx, sy): q for sx, sy, q in self.handles()}
        return [self.cmap(by[k]) for k in ((-1, -1), (1, -1), (1, 1), (-1, 1))]

    def spot(self, gx, gy):
        l, r, t, b = self.inner
        return QPointF((l + r + gx * (r - l)) / 2 - self.W / 2, (t + b + gy * (b - t)) / 2 - self.H / 2)

    def pivot_moved(self, reach):
        """Whether its pivot is off its frame, so far that no press in the frame or on its edge takes it: that is for the group and its
        handles. (What is in it moves: how far from the middle the pivot is says nothing.)"""
        x, y = self.to_local(self.pivot_pt())
        return math.hypot(max(0.0, abs(x - self.mx) - self.fw / 2), max(0.0, abs(y - self.my) - self.fh / 2)) > reach

    def scales_about(self):
        q = self.pivot_local()
        return q.x() * self.s * self.flip[0], q.y() * self.sy * self.flip[1]

    def kid_at(self, x, y):
        """The topmost of its clips at canvas point (x, y), or None."""
        inv, ok = self.gxf.inverted()
        if not ok:
            return None
        q = inv.map(QPointF(x, y))
        return next((b for b in self.kids if b.contains(q.x(), q.y())), None)

    def contains(self, x, y):
        return self.kid_at(*self.lmap(x, y)) is not None

    def grabs(self, x, y):
        """Whether a press at (x, y) takes hold of it once it is selected: anywhere in its frame."""
        x, y = self.to_local(QPointF(*self.lmap(x, y)))
        return abs(x - self.mx) <= self.fw / 2 and abs(y - self.my) <= self.fh / 2


def layer_box(c, W, H, t, fps, shift=(0.0, 0.0), near=False):
    """The Box of layer c at its time t: a group's round the layers of it that show then (GroupBox). near: round all of them, each
    at its moment nearest to t."""
    if not project.is_group(c):
        return Box(c, W, H, t, shift)
    kids, at = [], project.source_time(c, t)
    for tr in reversed(layoutrun.shown(c, W, H, at, fps)):
        if tr["kind"] == "audio" or tr.get("hidden"):
            continue
        ax, ay = project.anchored(c, tr, at)
        when = (lambda k: min(max(at - k["start_us"], 0), max(0, k["duration_us"] - 1))) if near else (lambda k: at - k["start_us"])
        kids += [layer_box(k, W, H, when(k), fps, (ax * W / 2, -ay * H / 2), near) for k in tr["clips"]
                 if k["type"] != "filter" and k.get("transform") is not None and (near or render.on_frame(k, at, fps))]
    return GroupBox(c, W, H, t, kids, shift)


def snap_others(boxes, moving, xf=None):
    """The boxes a drag of the clips `moving` (their ids) snaps to, of the visible boxes: the rest - a group that holds one of
    them by its other clips, not by its own outline (which goes along with the one dragged). Those clips are lifted onto
    the preview's canvas (xf: the transform of `boxes`' level there, None at the top)."""
    def holds(b):
        return getattr(b, "group", False) and any(k.clip["id"] in moving or holds(k) for k in b.kids)
    out = []
    for b in boxes:
        if b.clip["id"] in moving or b.lifted:
            continue
        if holds(b):
            out += snap_others(b.kids, moving, inner_xf(b, xf))
        else:
            out.append(b if xf is None else lift(b, xf))
    return out


def grabs(b, x, y):
    """A selected clip is taken hold of where it is (a selected group: anywhere in its box)."""
    return b.grabs(x, y) if getattr(b, "group", False) else b.contains(x, y)


class MaskGeo:
    """A clip's mask (or one of its effects' masks: m) at one time: its frame on the canvas
    and handle points."""

    def __init__(self, box, m=None):
        m = m if m is not None else box.clip["mask"]
        t = box.t
        v = lambda k, d: curves.value(m.get(k, d), t)
        self.box, self.m = box, m
        self.kind = v("kind", "rectangle")                      # (a shape can have keyframes)
        self.dw, self.dh = box.dw, box.dh                       # material size at scale 1
        self.cx, self.cy, self.rot = v("cx", 0.0), v("cy", 0.0), v("rotation", 0.0)
        self.mw, self.mh, self.feather = v("w", 1.0), v("h", 1.0), v("feather", 0.0)
        self.hw = 0.0 if self.kind in ("line", "mirror") else self.mw * self.dw / 2   # half size, clip px
        self.hh = 0.0 if self.kind == "line" else self.mh * self.dh / 2
        # (錨點 of a node's source: cx / cy place it, a point of the object aw x ah px - the frame unless mask_of says otherwise)
        self.ax, self.ay = v("anchor_x", 0.0), v("anchor_y", 0.0)
        self.aw, self.ah = m.get("anchor_size") or (self.mw * self.dw, self.mh * self.dh)
        self.off = nodegraph.anchor_offset(m, self.aw, self.ah, t)       # the anchor's place -> the centre, clip px
        self.local = QTransform().translate(self.cx * self.dw / 2 + self.off[0], -self.cy * self.dh / 2 + self.off[1]).rotate(self.rot)
        warp = m.get("warp")                                    # (a node's source put through a 透視 after it: clip px -> clip px)
        self.cxf = warp * box.xf() if warp is not None else box.xf()     # clip frame -> canvas
        self.xf = self.local * self.cxf                         # mask frame -> canvas

    def is_picture(self):
        """A picture or shape placed like a clip (not a mask that cuts one)."""
        return self.kind in ("shape", "text", "image", "video", "track", "compound", "waveform", "spectrum")

    def centre(self):
        return self.xf.map(QPointF(0, 0))

    def anchor_local(self):
        """The anchor (錨點) in the mask's own frame (from its centre, y down, clip px)."""
        return QPointF(self.ax * self.aw, -self.ay * self.ah)

    def anchor_pt(self):
        return self.xf.map(self.anchor_local())

    def anchored(self):
        return bool(self.ax or self.ay)

    def about_anchor(self, kind, q0, q, reach=0.0):
        """q of a size drag (pressed at q0, now at q, the mask's frame) as it would be with the anchor in the middle: the
        sizing is about the anchor, and the handle taken stays under the pointer. kind: "w", "h" or "wh". reach: how near the
        handle may be to the anchor and still size nothing, canvas px (of a small frame: a quarter of it)."""
        a = self.anchor_local()
        half = (self.mw * self.dw / 2, self.mh * self.dh / 2)
        hx, hy = math.copysign(half[0], q0.x()) - a.x(), math.copysign(half[1], q0.y()) - a.y()    # anchor -> handle
        dx, dy = q.x() - a.x(), q.y() - a.y()

        def far(x, y, w, h):
            d, size = (self.xf.map(a + v) - self.xf.map(a) for v in (QPointF(x, y), QPointF(w, h)))
            return math.hypot(d.x(), d.y()) > min(reach, math.hypot(size.x(), size.y()) / 4)

        def grown(num, den, *lever):                 # (a handle on the anchor's own line has nothing to size with)
            return max(0.0, num / den) if abs(den) > 1e-6 and far(*lever) else 1.0
        w, h = 2 * half[0], 2 * half[1]
        return QPointF(half[0] * grown(dx, hx, hx, 0.0, w, 0.0), half[1] * grown(dy, hy, 0.0, hy, 0.0, h)), \
            grown(dx * hx + dy * hy, hx * hx + hy * hy, hx, hy, w, h)

    def outline(self):
        """Canvas path of the mask edge (lines reach across the clip)."""
        path = QPainterPath()
        reach = 2 * math.hypot(self.dw, self.dh)
        if self.kind == "line":
            path.moveTo(-reach, 0)
            path.lineTo(reach, 0)
        elif self.kind == "mirror":
            for y in (-self.hh, self.hh):
                path.moveTo(-reach, y)
                path.lineTo(reach, y)
        elif self.kind == "circle":
            path.addEllipse(QPointF(0, 0), self.hw, self.hh)
        elif self.kind == masks.PATH:                   # (its parts, over the frame they lie across)
            path = masks.qpath(curves.value(self.m.get("paths"), self.box.t), 2 * self.hw, 2 * self.hh)
            path.translate(-self.hw, -self.hh)
        else:
            path.addRect(QRectF(-self.hw, -self.hh, 2 * self.hw, 2 * self.hh))
        return self.xf.map(path)

    def down(self):
        """Unit vector of the mask's 'down' on the canvas, and its half height there."""
        c, d = self.centre(), self.xf.map(QPointF(0, 1))
        u = d - c
        n = math.hypot(u.x(), u.y()) or 1.0
        u /= n
        e = self.xf.map(QPointF(0, self.hh))
        return u, math.hypot(e.x() - c.x(), e.y() - c.y())

    def handles(self, k):
        """[(name, canvas point)]; k = canvas px per screen px."""
        out = []
        if self.kind in ("rectangle", "circle", "compound", "image", "video", "track", "place", "shape", "text", "waveform", "spectrum", masks.PATH):
            out += [("w", self.xf.map(QPointF(self.hw, 0))), ("h", self.xf.map(QPointF(0, -self.hh))),
                    ("wh", self.xf.map(QPointF(self.hw, -self.hh)))]
            if self.is_picture():                   # (the clip box's eight: the sizing is about the centre either way)
                out += [("w", self.xf.map(QPointF(-self.hw, 0))), ("h", self.xf.map(QPointF(0, self.hh))),
                        ("wh", self.xf.map(QPointF(-self.hw, -self.hh))), ("wh", self.xf.map(QPointF(self.hw, self.hh))),
                        ("wh", self.xf.map(QPointF(-self.hw, self.hh)))]
        elif self.kind == "mirror":
            out.append(("h", self.xf.map(QPointF(0, -self.hh))))
        if self.kind == "place":                    # (a component's picture is moved and sized, not turned)
            return out
        u, hh = self.down()
        c = self.centre()
        out.append(("rot", c - u * (hh + ROT_PX * k)))
        if self.kind not in ("compound", "image", "video", "track", "shape", "text", "waveform", "spectrum"):      # (a picture mask has no feather)
            out.append(("feather", c + u * (hh + (14 + self.feather * 80) * k)))
        return out

    def contains(self, p):
        inv, ok = self.xf.inverted()
        if not ok:
            return False
        q = inv.map(p)
        if self.kind == "line":
            return abs(q.y()) < 12 * self.box.W / 1920 / max(abs(self.box.s), 1e-3)
        if self.kind == "mirror":
            return abs(q.y()) <= self.hh
        if self.kind == "circle":
            return (q.x() / max(self.hw, 1e-6)) ** 2 + (q.y() / max(self.hh, 1e-6)) ** 2 <= 1
        return abs(q.x()) <= self.hw and abs(q.y()) <= self.hh


def snap_angle(deg, free):
    if free:
        return round(deg / 15) * 15
    r = round(deg / 90) * 90
    return r if abs(deg - r) <= ANGLE_SNAP else deg


_STEPS = ((1, 0), (math.sqrt(0.5), math.sqrt(0.5)), (0, 1), (-math.sqrt(0.5), math.sqrt(0.5)))


def step45(dx, dy, most=None):
    """(dx, dy) turned to the nearest 45 degrees, as long as it was - or no further across than most (px, None: any)."""
    i = round(math.atan2(dy, dx) / (math.pi / 4)) % 8
    r = math.hypot(dx, dy) * (1 if i < 4 else -1)
    ux, uy = _STEPS[i % 4]
    if most is not None and ux and abs(r * ux) > most:
        r = math.copysign(most / abs(ux), r)
    return r * ux, r * uy


_NEXT = {}                          # id(rects) -> (rects, its starts sorted, each one's next along): _next_along


def _next_along(rects):
    """(the starts of rects sorted, [for each rect, the nearest one starting past its end that is side by side with it -
    the first of rects among equally near ones - or None], the gaps to those sorted, [the rect of each of those gaps]),
    kept for the list rects while it is the same object (a drag snaps to the same others at every mouse move)."""
    got = _NEXT.get(id(rects))
    if got is not None and got[0] is rects:
        return got[1:]
    order = sorted(range(len(rects)), key=lambda i: rects[i][0])        # (stable: the first of equal starts first)
    starts = [rects[i][0] for i in order]
    nxt = []
    for p in rects:
        q = None
        for k in range(bisect.bisect_right(starts, p[1]), len(order)):
            o = rects[order[k]]
            if o[3] > p[2] and o[2] < p[3]:
                q = o
                break
        nxt.append(q)
    by_gap = sorted((i for i, q in enumerate(nxt) if q is not None and q[0] - rects[i][1] == q[0] - rects[i][1]),
                    key=lambda i: nxt[i][0] - rects[i][1])
    gaps = [nxt[i][0] - rects[i][1] for i in by_gap]
    if len(_NEXT) >= 8:
        _NEXT.clear()
    _NEXT[id(rects)] = (rects, starts, nxt, gaps, by_gap)
    return starts, nxt, gaps, by_gap


def gap_snaps(lo, hi, clo, chi, rects, tol):
    """Equal spacing along one axis. lo / hi: the moved outline's span along it, clo / chi:
    across it; rects: the other clips' (lo, hi, clo, chi). Returns [(lo, gaps)]: where lo
    would go for the gap next to it to equal another one (centred between its neighbours, or
    as wide as a gap between two other clips), with the gaps to show as (a, b, across)."""
    def across(p, q):
        return (max(p[0], q[0]) + min(p[1], q[1])) / 2

    w, me = hi - lo, (clo, chi)
    row = [o for o in rects if o[3] > clo and o[2] < chi]          # side by side with it
    left = max((o for o in row if o[1] <= lo + tol), key=lambda o: o[1], default=None)
    right = min((o for o in row if o[0] >= hi - tol), key=lambda o: o[0], default=None)
    out = []
    if left and right and right[0] - left[1] >= w:
        nl = (left[1] + right[0] - w) / 2
        out.append((nl, [(left[1], nl, across(me, left[2:])), (nl + w, right[0], across(me, right[2:]))]))
    if not left and not right:
        return out
    # the gaps between other clips (each clip's to the next one side by side with it past its end: _next_along). A gap g is
    # of use only where it puts lo within tol of where it is (_snap takes no other): next to left that is g = lo - left's
    # end, next to right g = right's start - hi - only those are given, found among the gaps in order (each clip took a
    # pass over all the others: 2000 layers, 60 ms a mouse move; a grid, where every gap is the same, 80 ms).
    want = ([lo - left[1]] if left else []) + ([right[0] - hi] if right else [])
    _starts, nxt, gaps, by_gap = _next_along(rects)
    room = tol * 1.000001 + 1e-9                                    # (a little more: whether it is within tol is told below, as _snap does)
    near = sorted({by_gap[k] for v in want for k in range(bisect.bisect_left(gaps, v - room), bisect.bisect_right(gaps, v + room))})
    for i in near:
        p, q = rects[i], nxt[i]
        if p is left and q is right:
            continue
        g, seg = q[0] - p[1], (p[1], q[0], across(p[2:], q[2:]))
        if left and abs(left[1] + g - lo) < tol:
            out.append((left[1] + g, [(left[1], left[1] + g, across(me, left[2:])), seg]))
        if right and abs(right[0] - g - w - lo) < tol:
            out.append((right[0] - g - w, [(right[0] - g, right[0], across(me, right[2:])), seg]))
    return out
