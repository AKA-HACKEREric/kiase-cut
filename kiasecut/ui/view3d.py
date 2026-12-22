"""3D 視角: the preview seen from outside the scene, as Blender's 3D viewport (the editor's view only: nothing of it is saved or rendered).

It is for a level whose camera is on (a 3D 場景 that is opened): the picture is drawn by the renderer from a free camera of the view's own
(Preview.view3d.render_camera(): the main window puts it into the copy it renders), and over it the view draws a floor grid, the three
axes (X red, Y green - up -, Z blue - away), the scene's own camera as a pyramid and the outline of every plane.

Moving about is Blender's: the middle button turns the view round what it looks at, with Shift it slides it, with Ctrl it goes nearer or
farther (the wheel too); on a touchpad two fingers turn it, with Shift they slide it, with Ctrl they - or a pinch - go nearer or farther.
The view's picture itself is never zoomed: the pad's + / - go nearer / farther, 4 / 6 / 8 / 2 turn by a step (Ctrl: slide); the number pad's 1 / 3 / 7 look from the front / right / top (Ctrl: the opposite side), 0 looks through the
scene's camera (what is rendered), Home shows the whole scene, the pad's . puts the selected plane in the middle. Turning the view from
the camera's own view starts from where the camera is.

The selected plane's handles: arrows move along an axis, the small squares between two arrows move along both (each coloured as the
axis it leaves alone), the boxes scale, the rings turn. What a press would take (target_at) is lit while the pointer is over it; while
something is dragged only that is drawn, with the line of the axes it is held to, where it began and what the numbers are now.
G / S with Shift + an axis hold the other two.
"""
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPen, QPolygonF

from .. import assets, camera, curves, fx, gizmos, lights, project, propexpr, rack
from ..i18n import N_, tr
from . import mousebind

ORBIT_PER_PX = 0.4            # degrees a screen px of drag turns the view
ZOOM_PER_PX = 0.006           # (exponent of the distance)
TURN_STEP = 15.0              # degrees a number pad key turns the view
WHEEL_NOTCH = 0.14
GRID = 0.5                    # units (half heights) between grid lines
GRID_N = 8
RED, GREEN, BLUE = QColor(220, 70, 70), QColor(110, 190, 70), QColor(70, 130, 230)
GRID_COLOR = QColor(255, 255, 255, 38)
CAMERA_COLOR = QColor(255, 255, 255, 200)
PLANE_COLOR = QColor(120, 200, 255, 190)
SELECTED_COLOR = QColor(255, 170, 40)

PARTICLE_COLOR = QColor(255, 200, 60)
HOVER_COLOR = QColor(255, 245, 140)           # what a press would take now, and what is being dragged
HOVER_PLANE = QColor(255, 255, 255)
PLANE_IN, PLANE_OUT = 0.2, 0.4                # of an arrow's length: where along its two axes a two-axis square starts and ends
PLANE_EDGE_ON = 0.15                          # (a square seen nearer to edge-on than this is not there: a drag on it would run away)
PARTICLE_HANDLES = ("ewidth", "eheight", "erot", "speed", "spread_a", "spread_b", "aim", "accel")      # (the emitter's place is the plane's: its arrows)

NUMPAD = {Qt.Key_1: ("front", "back"), Qt.Key_3: ("right", "left"), Qt.Key_7: ("top", "bottom")}
SIDE_NAMES = {"front": N_("正面"), "back": N_("背面"), "right": N_("右側"), "left": N_("左側"), "top": N_("頂部"), "bottom": N_("底部")}
STEPS = {Qt.Key_4: (1, 0), Qt.Key_6: (-1, 0), Qt.Key_8: (0, 1), Qt.Key_2: (0, -1)}     # (the way a middle-button drag would go)


def marker(clip):
    """A 相機 or 燈光 object: drawn as what it is, not as a plane, and never scaled."""
    return camera.is_clip(clip) or lights.is_clip(clip)


def flat(b):
    """Whether box b of the preview stands for its clip in the 3D view: not a lifted copy of a clip inside a moved, scaled
    or turned group, nor of a group inside a group (preview.lift)."""
    return not getattr(b, "lifted", False) or (b.pxf is None and not getattr(b, "group", False))


class CamThing:
    """The scene's camera or its target as something the arrows move (stands where a plane's box does)."""
    clip_type = None

    def __init__(self, kind):
        self.kind = kind                                   # "camera" | "target"
        self.clip = {"id": "~" + kind, "type": "camera"}
        self.locked = False
        self.t = 0


class View3D:
    def __init__(self, preview):
        self.p = preview
        self.cam = None                  # the view's own camera (plain numbers), None until it is first used
        self.through = False             # looking through the scene's camera (nothing is changed then)
        self.nav = None                  # {"kind": "orbit" | "pan" | "zoom", "pos"}: a drag of the view
        self.live = {}                   # {clip id: {x, y, z, ...}} being dragged: the outlines follow before the edit is made
        self.drag = None                 # a drag of an arrow of the selected plane, or its middle
        self.modal = None                # G / R / S: the selected plane follows the pointer till a click (Esc puts it back)
        self.pdrag = None                # a drag of a handle of the selected particle system's emitter
        self.plive = {}                  # {field: value} of that drag (the handles follow before the edit is made)
        self.sel_cam = None              # "camera" | "target": the scene's camera or its target is what is selected (not a plane)
        self.pointer = None              # where the pointer is over the view (None: not over it): what is under it is lit
        self.lit = None                  # target_at(pointer) as it was last drawn
        self.ortho = False               # an orthographic view (numpad 5; numpad 1 / 3 / 7 go to one, turning the view goes back, as Blender's
        self.auto_ortho = False          #  Auto Perspective - auto_ortho: it came from a numpad side, so turning ends it)
        self.side = None                 # the numpad side the view looks from (its name is shown), None once it is turned

    # -- the cameras ------------------------------------------------------------------------------------------------------------
    def level_on(self):
        """Whether the open level is a scene: its camera is on, or it has a 相機 object."""
        view = self.p.view or {}
        return camera.on(view.get("camera")) or camera.has_clips(view.get("tracks") or [])

    def has_target(self):
        """Whether the scene's camera looks at a target (a 相機 object that is turned by its angles has none)."""
        obj = self.active_object()
        return obj is None or any(k in obj["camera"] for k in ("tx", "ty", "tz"))

    def light_objects(self):
        """[(clip, its place in the world, the way it shines)] of the 燈光 objects playing now, with what is being dragged on them."""
        view = self.p.view or {}
        t_us = self.time()
        out = []
        for tr in view.get("tracks") or []:
            if tr["kind"] == "audio" or not project.visible(tr):
                continue
            for c in tr["clips"]:
                if lights.is_clip(c) and c["start_us"] <= t_us < c["start_us"] + c["duration_us"]:
                    moved = self._now(c, t_us)
                    moved = dict(moved, transform=dict(moved.get("transform") or {}, **self.live.get(c["id"], {})))
                    got = lights.read(moved, project.stepped(c, t_us - c["start_us"]), self.p.W, self.p.H)
                    out.append((c, np.array(got["place"]), -np.array(got["to"])))
        return out

    def pick_light(self, pos):
        """The 燈光 object whose icon the pointer is on, or None."""
        if self.through:
            return None
        seen, k = self.seen(), self.p._k()
        m = self._canvas(pos)
        for c, place, _way in self.light_objects():
            at = seen.point(place)
            if at is not None and math.hypot(at[0] - m.x(), at[1] - m.y()) <= 12 * k:
                return c
        return None

    def _paint_lights(self, p, k, seen):
        for c, place, way in self.light_objects():
            at = seen.point(place)
            if at is None:
                continue
            under = self._under("light", c["id"])
            color = HOVER_COLOR if under else SELECTED_COLOR if c["id"] in self.p.selected_ids else PARTICLE_COLOR
            mid = QPointF(*at)
            kind = c["light"].get("kind")
            p.setPen(QPen(color, (3.0 if under else 1.5) * k))
            p.setBrush(Qt.NoBrush)
            if kind == "ambient":
                p.drawChord(QRectF(mid.x() - 10 * k, mid.y() - 6 * k, 20 * k, 20 * k), 0, 180 * 16)
                continue
            p.drawEllipse(mid, 5 * k, 5 * k)
            for i in range(8):
                a = i * math.pi / 4
                p.drawLine(mid + QPointF(math.cos(a) * 8 * k, math.sin(a) * 8 * k), mid + QPointF(math.cos(a) * 12 * k, math.sin(a) * 12 * k))
            if kind == "sun":                                  # (a line the way it shines)
                seg = seen.segment(place, place + way * self.p.H * 0.45)
                if seg is not None:
                    p.setPen(QPen(color, 1.25 * k, Qt.DashLine))
                    p.drawLine(QPointF(*seg[0]), QPointF(*seg[1]))
                    p.setBrush(color)
                    p.drawEllipse(QPointF(*seg[1]), 3 * k, 3 * k)
                    p.setBrush(Qt.NoBrush)

    def _now(self, c, t_us):
        """Camera or light object c as it is drawn at t_us of the level: with what its expressions and LFOs make of its numbers."""
        if not c.get("expr"):
            return c
        return propexpr.at(c, t_us - c["start_us"], rack.values(self.p.view, t_us))

    def active_object(self):
        """The 相機 object (camera.is_clip) the scene is seen with now - the topmost one that is playing - or None."""
        view = self.p.view or {}
        if not self.level_on():
            return None
        t_us, fps = self.time(), view.get("fps", 30)
        for tr in reversed(view.get("tracks") or []):
            if tr["kind"] == "audio" or not project.visible(tr):
                continue
            for c in reversed(tr["clips"]):
                if camera.is_clip(c) and c["start_us"] <= t_us < c["start_us"] + c["duration_us"]:
                    return c
        return None

    def scene_camera(self):
        """The camera the scene is seen with (a 相機 object's, else the scene's own), with what is being dragged on top of it."""
        cam = (self.p.view or {}).get("camera")
        if not camera.on(cam):
            cam = {"on": True} if self.level_on() else cam
        if cam is None:
            return None
        obj = self.active_object()
        if obj is not None:
            c = self._now(obj, self.time())
            c = dict(c, transform=dict(c.get("transform") or {}, **self.live.get(obj["id"], {})))
            cam = camera.from_clip(c, project.stepped(obj, self.time() - obj["start_us"]))
        for name in ("camera", "target"):
            live = self.live.get("~" + name)
            if live:
                cam = dict(cam, **{(("t" if name == "target" else "") + k): v for k, v in live.items() if k in "xyz"})
        return cam

    def available(self):
        return bool(self.p.view) and camera.on(self.scene_camera())

    def time(self):
        return self.p.t_us

    def _from_scene_camera(self):
        real = dict(self.scene_camera() or {"on": True})
        _f, c, tg, _axes = camera._pose(real, self.time(), self.p.W, self.p.H)
        cam = {"on": True, "fov": float(curves.value(real.get("fov", camera.FOV), self.time()))}
        cam.update(camera._units(c, self.p.W, self.p.H))
        cam.update(camera._units(tg, self.p.W, self.p.H, "t"))
        return cam

    def start(self):
        """From the scene's camera, a little round the side and farther away - where the whole scene shows."""
        cam = self._from_scene_camera()
        cam.update(camera.orbit(cam, 0, self.p.W, self.p.H, 35.0, 22.0, per_px=1.0))
        cam.update(camera.dolly(cam, 0, self.p.W, self.p.H, 200.0))
        self.cam, self.through = cam, False

    def render_camera(self):
        """The camera the renderer draws from, or None for the scene's own (looking through it)."""
        if self.cam is None:
            self.start()
        return None if self.through else dict(self.shown_cam(), free=True)

    def shown_cam(self):
        """The view's own camera as it draws: orthographic when that is on."""
        return camera.as_ortho(self.cam, 0, self.p.W, self.p.H) if self.ortho else self.cam

    def seen(self):
        if self.cam is None:
            self.start()
        cam = self.scene_camera() if self.through else self.shown_cam()
        return camera.Seen(cam, self.time() if self.through else 0, self.p.W, self.p.H)

    def _changed(self):
        self.p.view3dChanged.emit()
        self.p.update()

    # -- moving about ---------------------------------------------------------------------------------------------------------
    def _leave_camera_view(self):
        if self.cam is None:
            self.start()
        if self.through:
            self.cam = self._from_scene_camera()
            self.through = False

    def _apply(self, units):
        self.cam.update({k: round(float(v), 5) for k, v in units.items()})
        self._changed()

    def orbit(self, dx, dy):
        self._leave_camera_view()
        if self.auto_ortho:
            self.ortho = self.auto_ortho = False
        self.side = None
        self._apply(camera.orbit(self.cam, 0, self.p.W, self.p.H, dx, dy, per_px=ORBIT_PER_PX))

    def pan(self, dx, dy):
        """dx, dy: canvas px at the plane the view looks at."""
        self._leave_camera_view()
        self._apply(camera.track(self.cam, 0, self.p.W, self.p.H, dx, dy))

    def zoom(self, amount):
        """amount > 0: nearer."""
        self._leave_camera_view()
        self._apply(camera.dolly(self.cam, 0, self.p.W, self.p.H, -amount, per_px=1.0))

    def look_from(self, name):
        self._leave_camera_view()
        if not self.ortho:
            self.ortho = self.auto_ortho = True
        self.side = name
        self._apply(camera.look_from(self.cam, 0, self.p.W, self.p.H, name))

    def toggle_ortho(self):
        """Numpad 5: orthographic / perspective."""
        self._leave_camera_view()
        self.ortho, self.auto_ortho = not self.ortho, False
        self._changed()

    def view_name(self):
        """What the corner says: 「正面 正交」, 「使用者 透視」... ("" while looking through the scene's camera)."""
        if self.cam is None or self.through:
            return ""
        return (tr(SIDE_NAMES[self.side]) if self.side else tr("使用者")) + " " + (tr("正交") if self.ortho else tr("透視"))

    def camera_view(self):
        self.through = True
        self._changed()

    def frame(self, points=None):
        """Put what the view looks at in the middle: the middle of the scene (or of the points), from the distance the whole of it shows."""
        self._leave_camera_view()
        s = self.p.H / 2.0
        pts = points if points else self.scene_points()
        if not pts:
            pts = [np.zeros(3)]
        lo, hi = np.min(pts, axis=0), np.max(pts, axis=0)
        mid, size = (lo + hi) / 2.0, max(float(np.linalg.norm(hi - lo)), s)
        _f, c, tg, _axes = camera._pose(self.cam, 0, self.p.W, self.p.H)
        v = c - tg
        n = float(np.linalg.norm(v)) or 1.0
        fov = float(curves.value(self.cam.get("fov", camera.FOV), 0))
        dist = size * 0.75 / math.tan(math.radians(fov) / 2.0)
        self.cam.update(camera._units(mid + v / n * dist, self.p.W, self.p.H))
        self.cam.update(camera._units(mid, self.p.W, self.p.H, "t"))
        self._changed()

    def selected_corners(self):
        """The corners of the selected clip's plane; a clip inside a moved, scaled or turned group (no plane of its own
        here) the plane of the outermost group it is in; None: none."""
        planes = self.plane_corners()
        if self.p.selected_id in planes:
            return planes[self.p.selected_id]
        got = self.p._find_box(self.p.selected_id)
        return planes.get(got[2][0].clip["id"]) if got and got[2] else None

    def scene_points(self):
        pts = []
        for corners in self.plane_corners().values():
            pts += corners
        return pts

    # -- the planes -----------------------------------------------------------------------------------------------------------
    def plane_corners(self):
        """{clip id: [4 world points]} of the clips showing now: the corners of each plane."""
        out = {}
        W, H = self.p.W, self.p.H
        for b in self.p.visible_boxes():
            c = b.clip
            if not flat(b):                                     # (a clip of a moved, scaled or turned group: not a plane of its own here)
                continue
            if c["type"] == "audio" or c.get("transform") is None or marker(c):                # (a camera or light object is drawn as what it is)
                continue
            t = project.stepped(c, b.t)
            tf = dict(c["transform"], **self.live.get(c["id"], {}))
            sx, sy = abs(self.live.get(c["id"], {}).get("scale", b.s)), abs(self.live.get(c["id"], {}).get("scale_y", b.sy))
            hw, hh = b.bw * sx / 2.0, b.bh * sy / 2.0
            out[c["id"]] = camera.world_of(tf, t, W, H, [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)])
        return out

    # -- the selected plane: its arrows ---------------------------------------------------------------------------------------
    AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, -1.0, 0.0), "z": (0.0, 0.0, 1.0)}          # (y is up: the world's y goes down)
    COLORS = {"x": RED, "y": GREEN, "z": BLUE}
    RINGS = {"rx": ("x", "rot_x", (0.0, 1.0, 0.0)), "ry": ("y", "rot_y", (1.0, 0.0, 0.0)), "rz": ("z", "rotation", (1.0, 0.0, 0.0))}   # (axis, field, a point of the plane that goes round it)
    NORMALS = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}      # (right-handed: for the angles; the picture's y goes down)
    RING_AT = 0.8                                   # a ring's radius, of an arrow's length
    BOX_AT = 0.55                                   # where on an arrow's length the scale box of its axis is
    ARROW_PX = 110                                  # screen px an arrow is long, whatever the distance

    def selected(self):
        """(box, clip) of the one plane that is selected and can be moved, or None."""
        if self.sel_cam and not self.through and camera.on(self.scene_camera()):
            return CamThing(self.sel_cam)
        if len(self.p.selected_ids) != 1:
            return None
        for b in self.p.visible_boxes():
            if b.clip["id"] == self.p.selected_id and flat(b) and not b.locked and b.clip.get("transform") is not None and b.clip["type"] != "audio":
                return b
        return None

    def values(self, b):
        """The plane's own numbers now (what is being dragged on top of the clip's)."""
        if isinstance(b, CamThing):
            _f, c, tg, _axes = camera._pose(self.scene_camera(), self.time(), self.p.W, self.p.H)
            u = camera._units(c if b.kind == "camera" else tg, self.p.W, self.p.H)
            return dict(u, rot_x=0.0, rot_y=0.0, rotation=0.0, scale=1.0, scale_y=1.0)
        tf, t = b.clip["transform"], project.stepped(b.clip, b.t)
        live = self.live.get(b.clip["id"], {})
        get = lambda key, default=0.0: float(live[key]) if key in live else float(curves.value(tf.get(key, default), t))
        out = {k: get(k, 1.0 if k == "scale" else 0.0) for k in ("x", "y", "z", "rot_x", "rot_y", "rotation", "scale")}
        out["scale_y"] = get("scale_y", out["scale"])                 # (without its own it follows the X scale)
        return out

    def origin(self, v):
        s = self.p.H / 2.0
        return np.array([v["x"] * self.p.W / 2.0, -v["y"] * s, v["z"] * s])

    def arrow_length(self, seen, o, k):
        z = seen.space(o)[2]
        return max(z, 1e-3) * self.ARROW_PX * k / seen.f

    def arrows(self, seen, o, k):
        """{axis: (tip world point, tip on the picture or None)} of the three arrows of a plane whose middle is at o."""
        n = self.arrow_length(seen, o, k)
        out = {}
        for a, d in self.AXES.items():
            tip = o + np.array(d) * n
            out[a] = (tip, seen.point(tip))
        return out

    def _canvas(self, pos):
        return QPointF(*self.p._to_canvas(pos))

    def _ray(self, pos):
        m = self._canvas(pos)
        return self.seen().ray(m.x(), m.y())

    @staticmethod
    def _on_axis(ray, o, axis):
        """How far along the axis (a unit vector) through o the point nearest the line of sight is, or None when they are parallel."""
        c, d = ray
        w = o - c
        b, dd, ee = float(axis @ d), float(axis @ w), float(d @ w)
        denom = 1.0 - b * b
        return None if denom < 1e-6 else (b * ee - dd) / denom

    @staticmethod
    def _in_plane(ray, o, n):
        """The point where the line of sight meets the plane through o with normal n, or None."""
        c, d = ray
        den = float(d @ n)
        if abs(den) < 1e-6:
            return None
        t = float((o - c) @ n) / den
        return c + d * t if t > 0 else None

    PLANES = {"xy": "z", "xz": "y", "yz": "x"}          # (a two-axis square -> the axis it leaves alone)

    def plane_squares(self, seen, o, k):
        """{"xy" | "xz" | "yz": its four corners on the picture} of the two-axis squares that can be seen."""
        n = self.arrow_length(seen, o, k)
        to_eye = seen.ray(*seen.point(o))[1] if seen.point(o) is not None else None
        out = {}
        for name, normal in self.PLANES.items():
            if to_eye is None or abs(float(to_eye @ np.array(self.AXES[normal]))) < PLANE_EDGE_ON:
                continue
            a, b = (np.array(self.AXES[c]) for c in name)
            pts = [seen.point(o + (a * u + b * v) * n) for u, v in ((PLANE_IN, PLANE_IN), (PLANE_OUT, PLANE_IN), (PLANE_OUT, PLANE_OUT), (PLANE_IN, PLANE_OUT))]
            if all(q is not None for q in pts):
                out[name] = pts
        return out

    def hit_arrow(self, pos):
        """(handle, box) when the pointer is on a handle of the selected plane, else None: "x" | "y" | "z" an arrow, "xy" | "xz" | "yz" a two-axis
        square, "sx" | "sy" | "su" a scale box, "rx" | "ry" | "rz" a ring, "plane" the middle of what is only moved."""
        b = self.selected()
        if b is None or self.through:
            return None
        seen, k = self.seen(), self.p._k()
        o = self.origin(self.values(b))
        mid = seen.point(o)
        if mid is None:
            return None
        m = self._canvas(pos)
        near = lambda q, r: q is not None and math.hypot(q[0] - m.x(), q[1] - m.y()) <= r * k
        if near(mid, 8):
            return ("plane" if isinstance(b, CamThing) or marker(b.clip) else "su"), b
        if not isinstance(b, CamThing) and not marker(b.clip):
            n = self.arrow_length(seen, o, k)
            for a in ("x", "y"):
                if near(seen.point(o + np.array(self.AXES[a]) * n * self.BOX_AT), 8):
                    return "s" + a, b
        arrows = self.arrows(seen, o, k)
        for a, (_tip, at) in arrows.items():
            if near(at, 9):
                return a, b
        for name, pts in self.plane_squares(seen, o, k).items():
            if QPolygonF([QPointF(*q) for q in pts]).containsPoint(m, Qt.OddEvenFill):
                return name, b
        if not isinstance(b, CamThing):
            ring = self.hit_ring(pos, o, seen, k)
            if ring is not None:
                return ring, b
        for a, (_tip, at) in arrows.items():                      # (the shafts' outer part, after the rings that cross them)
            if at is not None and self._to_segment(m, [mid[i] + (at[i] - mid[i]) * 0.65 for i in (0, 1)], at) <= 5 * k:
                return a, b
        return None

    @staticmethod
    def _to_segment(m, a, b):
        """How far the point m is from the line piece a-b, on the picture."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = dx * dx + dy * dy
        t = 0.0 if n < 1e-9 else min(1.0, max(0.0, ((m.x() - a[0]) * dx + (m.y() - a[1]) * dy) / n))
        return math.hypot(a[0] + t * dx - m.x(), a[1] + t * dy - m.y())

    def ring_points(self, o, axis, r):
        n = np.array(self.NORMALS[axis])
        b1 = np.cross(n, [0.0, 0.0, 1.0] if axis != "z" else [1.0, 0.0, 0.0])
        b1 /= np.linalg.norm(b1)
        b2 = np.cross(n, b1)
        return [o + r * (b1 * math.cos(i * math.pi / 24) + b2 * math.sin(i * math.pi / 24)) for i in range(49)]

    def hit_ring(self, pos, o, seen, k):
        """"rx" | "ry" | "rz" when the pointer is on one of the three rings round the selected plane."""
        n = self.arrow_length(seen, o, k) * self.RING_AT
        m = self._canvas(pos)
        best = None
        for name, (axis, _key, _u) in self.RINGS.items():
            pts = self.ring_points(o, axis, n)
            for a, b in zip(pts, pts[1:]):
                seg = seen.segment(a, b)
                if seg is None:
                    continue
                (x0, y0), (x1, y1) = seg
                dx, dy = x1 - x0, y1 - y0
                L = dx * dx + dy * dy
                t = 0.0 if L < 1e-9 else min(1.0, max(0.0, ((m.x() - x0) * dx + (m.y() - y0) * dy) / L))
                d = math.hypot(x0 + t * dx - m.x(), y0 + t * dy - m.y())
                if d <= 6 * k and (best is None or d < best[0]):
                    best = (d, name)
        return None if best is None else best[1]

    def _ring_angle(self, ray, o, axis):
        n = np.array(self.NORMALS[axis])
        q = self._in_plane(ray, o, n)
        if q is None:
            return None
        b1 = np.cross(n, [0.0, 0.0, 1.0] if axis != "z" else [1.0, 0.0, 0.0])
        b1 /= np.linalg.norm(b1)
        b2 = np.cross(n, b1)
        d = q - o
        return math.atan2(float(d @ b2), float(d @ b1))

    def _ring_sign(self, v0, name):
        """+1 when a bigger number in the ring's field turns the plane the way the ring's angle grows (-1 the other way)."""
        axis, key, u = self.RINGS[name]
        u = np.array(u)
        n = np.array(self.NORMALS[axis])
        b1 = np.cross(n, [0.0, 0.0, 1.0] if axis != "z" else [1.0, 0.0, 0.0])
        b1 /= np.linalg.norm(b1)
        b2 = np.cross(n, b1)

        def ang(value):
            tf = {"rot_x": v0["rot_x"], "rot_y": v0["rot_y"], "rotation": v0["rotation"]}
            tf[key] = value
            r = camera._rot(tf["rot_x"], tf["rot_y"], tf["rotation"])
            q = r @ u
            return math.atan2(float(q @ b2), float(q @ b1))
        step = (ang(v0[key] + 5.0) - ang(v0[key]) + math.pi) % (2 * math.pi) - math.pi
        return 1.0 if step >= 0 else -1.0

    def on_body(self, pos):
        """True when the pointer is on the selected plane (a drag from there moves it in the picture's plane)."""
        b = self.selected()
        if b is None or isinstance(b, CamThing) or self.through:
            return False
        return self.nearest(pos) == b.clip["id"]

    def target_at(self, pos):
        """What a press at pos takes - the one answer both the press and what is lit under the pointer go by:
        ("handle", name, box) | ("emitter", id, handle) | ("body", clip id) | ("light", clip id) | ("camera" | "target", None) |
        ("clip", clip id) | None."""
        if self.through:
            lamp = None
        else:
            hit = self.hit_arrow(pos)
            if hit is not None:
                return "handle", hit[0], hit[1]
            h = self.hit_phandle(pos)
            if h is not None:
                return "emitter", h["id"], h
            lamp = self.pick_light(pos)
        if lamp is not None:
            return "light", lamp["id"]
        thing = self.pick_camera(pos)
        if thing is not None:                                    # (an icon over the plane is picked, not the plane dragged)
            return thing, None
        if self.on_body(pos):
            return "body", self.p.selected_id
        cid = self.nearest(pos)
        return None if cid is None else ("clip", cid)

    # -- what is under the pointer --------------------------------------------------------------------------------------------
    def busy(self):
        return self.drag is not None or self.pdrag is not None or self.modal is not None or self.nav is not None

    def hover(self, pos):
        """The pointer is at pos (None: it left): light what is under it and give the pointer the shape that goes with it."""
        self.pointer = pos
        if self.busy():
            return
        got = None if pos is None else self.target_at(pos)
        if self._same(got) != self._same(self.lit):
            self.lit = got
            self.p.update()
        self._cursor(got)

    @staticmethod
    def _same(t):
        return None if t is None else t[:2]

    def _cursor(self, t):
        if t is None:
            self.p.unsetCursor()
        else:
            self.p.setCursor(Qt.OpenHandCursor if t[0] in ("handle", "emitter") else Qt.SizeAllCursor if t[0] == "body" else Qt.PointingHandCursor)

    # -- events ---------------------------------------------------------------------------------------------------------------
    def mouse_press(self, e):
        if self.modal is not None:                            # (the click that keeps a G / R / S, or the right button that puts it back)
            if e.button() in (Qt.LeftButton, Qt.RightButton):
                self.modal_end(e.button() == Qt.LeftButton)
            return True
        if e.button() == Qt.LeftButton:
            self.pointer = e.position()
            got = self.target_at(e.position())
            if got is not None and got[0] == "handle":
                self.start_drag(got[1], got[2], e.position())
            elif got is not None and got[0] == "emitter":
                self.start_phandle(e.position())
            elif got is not None and got[0] == "body":
                self.start_drag("plane", self.selected(), e.position())
            else:
                self.pick(e.position(), bool(e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)))
            if self.drag is not None or self.pdrag is not None:
                self.p.setCursor(Qt.ClosedHandCursor)
                self.p.update()
            else:
                self.lit = None
                self.hover(e.position())
            return True
        kind = mousebind.pick("view3d", e, ("zoom", "pan", "orbit"))     # (按鍵行為: the middle button; Ctrl, Shift)
        if kind is not None:
            self.nav = {"kind": kind, "pos": e.position(), "button": e.button()}
            self.p.setCursor(Qt.SizeVerCursor if kind == "zoom" else Qt.SizeAllCursor)
            return True
        return False

    def mouse_move(self, e):
        self.pointer = e.position()
        if self.modal is not None:
            self.modal_move(e.position())
            return True
        if self.drag is not None:
            self.drag_move(e.position())
            return True
        if self.pdrag is not None:
            self.phandle_move(e.position(), bool(e.modifiers() & Qt.AltModifier))
            return True
        if self.nav is None:
            if e.buttons() == Qt.NoButton:
                self.hover(e.position())
            return True                                       # (nothing of the flat view's pointer work is done here)
        d = e.position() - self.nav["pos"]
        self.nav["pos"] = e.position()
        if self.nav["kind"] == "orbit":
            self.orbit(d.x(), d.y())
        elif self.nav["kind"] == "pan":
            k = self.p._k()
            self.pan(d.x() * k, d.y() * k)
        else:
            self.zoom(-d.y() * ZOOM_PER_PX)
        return True

    def mouse_release(self, e):
        if self.drag is not None and e.button() == Qt.LeftButton:
            self.drag_end()
            self.lit = None
            self.hover(e.position())
            return True
        if self.pdrag is not None and e.button() == Qt.LeftButton:
            self.phandle_end()
            self.lit = None
            self.hover(e.position())
            return True
        if self.nav is not None and e.button() == self.nav["button"]:
            self.nav = None
            self.lit = None
            self.p.unsetCursor()
            self.hover(e.position())
            return True
        return False

    def swipe(self, dx, dy, shift=False, ctrl=False):
        """Two fingers on a touchpad went (dx, dy) screen px: as a middle-button drag that far (Shift slides, Ctrl goes nearer or farther)."""
        if ctrl:
            self.zoom(-dy * ZOOM_PER_PX)
        elif shift:
            k = self.p._k()
            self.pan(dx * k, dy * k)
        else:
            self.orbit(dx, dy)

    def pinch(self, factor):
        """A touchpad's pinch: factor > 1 (the fingers apart) goes that much nearer."""
        self.zoom(math.log(max(factor, 1e-3)))

    def key_step(self, e):
        """The number pad's steps: + / - nearer / farther, 4 / 6 / 8 / 2 turn (Ctrl: slide). A function to call, or None."""
        k, ctrl = e.key(), bool(e.modifiers() & Qt.ControlModifier)
        if not e.modifiers() & Qt.KeypadModifier:
            return None
        if k in (Qt.Key_Plus, Qt.Key_Minus):
            return lambda: self.zoom(WHEEL_NOTCH if k == Qt.Key_Plus else -WHEEL_NOTCH)
        if k not in STEPS:
            return None
        x, y = STEPS[k]
        if ctrl:
            return lambda: self.pan(x * 40 * self.p._k(), y * 40 * self.p._k())
        return lambda: self.orbit(x * TURN_STEP / ORBIT_PER_PX, y * TURN_STEP / ORBIT_PER_PX)

    def wheel(self, notches, shift=False, ctrl=False):
        k = self.p._k()
        if shift:
            self.pan(0.0, notches * 40 * k)
        elif ctrl:
            self.pan(notches * 40 * k, 0.0)
        else:
            self.zoom(notches * WHEEL_NOTCH)
        return True

    def key_action(self, e):
        """What key event e does in this view (a function to call), or None."""
        k, mods = e.key(), e.modifiers()
        if mods & (Qt.AltModifier | Qt.ShiftModifier):
            return None
        if (step := self.key_step(e)) is not None:
            return step
        if k in NUMPAD:
            side = NUMPAD[k][1 if mods & Qt.ControlModifier else 0]
            return lambda: self.look_from(side)
        if k == Qt.Key_5 and mods & Qt.KeypadModifier:
            return self.toggle_ortho
        if mods & Qt.ControlModifier:
            return None
        grab = {Qt.Key_G: "move", Qt.Key_R: "rotate", Qt.Key_S: "scale"}.get(k)
        sel = self.selected() if grab and not self.through else None
        if sel is not None and (grab != "move" if isinstance(sel, CamThing) else marker(sel.clip) and grab == "scale"):
            return None                                        # (the camera is only moved)
        if grab and sel is not None and self.drag is None:
            return lambda: self.modal_begin(grab)
        if k == Qt.Key_0:
            return self.camera_view
        if k == Qt.Key_Home:
            return self.frame
        if k == Qt.Key_Period:
            return lambda: self.frame(self.selected_corners())
        return None

    # -- picking and dragging the planes ------------------------------------------------------------------------------------------
    def pick(self, pos, add):
        """A click: the nearest plane the line of sight goes through is selected (none: nothing is)."""
        lamp = self.pick_light(pos)
        if lamp is not None:                                  # (a light object is a clip: picked like one)
            self.sel_cam = None
            self.p.clipPicked.emit(lamp)
            return
        thing = self.pick_camera(pos)
        obj = self.active_object()
        if thing == "camera" and obj is not None:             # (a camera object is a clip: picked like one)
            self.sel_cam = None
            self.p.clipPicked.emit(obj)
            return
        if thing is not None:
            self.sel_cam = thing
            self.p.selectionPicked.emit(set(), None)
            self.p.update()
            return
        self.sel_cam = None
        cid = self.nearest(pos)
        clip = None
        if cid is not None:
            clip = next((b.clip for b in self.p.visible_boxes() if b.clip["id"] == cid), None)
        if clip is None:
            if not add:
                self.p.selectionPicked.emit(set(), None)
        elif add:
            ids = set(self.p.selected_ids) ^ {clip["id"]}
            self.p.selectionPicked.emit(ids, clip["id"] if clip["id"] in ids else next(iter(ids), None))
        else:
            self.p.clipPicked.emit(clip)

    def nearest(self, pos):
        """The id of the plane nearest the viewer that the line of sight through pos goes through, or None."""
        c, d = self._ray(pos)
        best = None
        for cid, pts in self.plane_corners().items():
            e1, e2 = pts[1] - pts[0], pts[3] - pts[0]
            n = np.cross(e1, e2)
            den = float(d @ n)
            if abs(den) < 1e-9:
                continue
            t = float((pts[0] - c) @ n) / den
            if t <= 0:
                continue
            q = c + d * t - pts[0]
            u, v = float(q @ e1) / float(e1 @ e1), float(q @ e2) / float(e2 @ e2)
            if 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0 and (best is None or t < best[0]):
                best = (t, cid)
        return None if best is None else best[1]

    def pick_camera(self, pos):
        """"camera" when the pointer is on the scene's camera (its apex or a line of its pyramid), "target" on the point it looks at, else None."""
        real = self.scene_camera()
        if not camera.on(real) or self.through:
            return None
        seen, k = self.seen(), self.p._k()
        m = self._canvas(pos)
        c, corners, tg = camera.frustum(real, self.time(), self.p.W, self.p.H)
        at = seen.point(tg) if self.has_target() else None
        if at is not None and math.hypot(at[0] - m.x(), at[1] - m.y()) <= 10 * k:
            return "target"
        edges = [(c, q) for q in corners] + [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        for a, b in edges:
            seg = seen.segment(a, b)
            if seg is None:
                continue
            (x0, y0), (x1, y1) = seg
            dx, dy = x1 - x0, y1 - y0
            n = dx * dx + dy * dy
            t = 0.0 if n < 1e-9 else min(1.0, max(0.0, ((m.x() - x0) * dx + (m.y() - y0) * dy) / n))
            if math.hypot(x0 + t * dx - m.x(), y0 + t * dy - m.y()) <= 7 * k:
                return "camera"
        return None

    def _emit_live(self, b, vals):
        self.live[b.clip["id"]] = dict(vals)
        if not isinstance(b, CamThing):
            self.p.paramsLive.emit(b.clip["id"], "transform", dict(vals))
        self.p.update()

    def _end_live(self, b, keep):
        vals = self.live.pop(b.clip["id"], None)
        if isinstance(b, CamThing):                          # (the camera: an edit of its own fields)
            if vals and keep:
                self.p.sceneCameraEdited.emit({(("t" if b.kind == "target" else "") + k): v for k, v in vals.items()})
            self.p.update()
        elif vals and keep:
            self.p.paramsCommitted.emit(b.clip["id"], "transform", vals)
        elif vals:
            self.p.grabCancelled.emit()
        self.p.update()

    def _moved(self, v0, dv, keys="xyz"):
        """The x, y, z that follow a move of dv (world px) from the numbers v0."""
        s = self.p.H / 2.0
        out = {}
        if "x" in keys:
            out["x"] = round(v0["x"] + dv[0] / (self.p.W / 2.0), 5)
        if "y" in keys:
            out["y"] = round(v0["y"] - dv[1] / s, 5)
        if "z" in keys:
            out["z"] = round(v0["z"] + dv[2] / s, 5)
        return out

    def start_drag(self, kind, b, pos):
        v0 = self.values(b)
        o0 = self.origin(v0)
        seen = self.seen()
        ray = self._ray(pos)
        if kind == "plane" or kind in self.PLANES:
            n = np.array(self.AXES[self.PLANES[kind]]) if kind in self.PLANES else seen.axes[2]
            self.drag = {"kind": kind, "b": b, "v0": v0, "start": self._in_plane(ray, o0, n), "n": n, "o0": o0, "moved": False}
        elif kind == "su":
            mid, m = seen.point(o0), self._canvas(pos)
            r = math.hypot(m.x() - mid[0], m.y() - mid[1]) if mid else 0.0
            self.drag = {"kind": kind, "b": b, "v0": v0, "start": max(r, 1.0), "mid": mid, "moved": False}
        elif kind in self.RINGS:
            a0 = self._ring_angle(ray, o0, self.RINGS[kind][0])
            self.drag = {"kind": kind, "b": b, "v0": v0, "start": a0, "last": a0, "cum": 0.0, "sign": self._ring_sign(v0, kind), "o0": o0, "moved": False}
        elif kind in ("sx", "sy"):
            a = np.array(self.AXES[kind[1]])
            s0 = self._on_axis(ray, o0, a)
            self.drag = {"kind": kind, "b": b, "v0": v0, "start": s0 if s0 and abs(s0) > 1e-6 else None, "a": a, "o0": o0, "moved": False}
        else:
            a = np.array(self.AXES[kind])
            self.drag = {"kind": kind, "b": b, "v0": v0, "start": self._on_axis(ray, o0, a), "a": a, "o0": o0, "moved": False}

    def drag_move(self, pos):
        d = self.drag
        self.pointer = pos
        ray = self._ray(pos)
        if d["start"] is None:
            return
        if d["kind"] == "su":
            m, mid = self._canvas(pos), d["mid"]
            f = max(0.01, math.hypot(m.x() - mid[0], m.y() - mid[1]) / d["start"])
            vals = {"scale": round(d["v0"]["scale"] * f, 5), "scale_y": round(d["v0"]["scale_y"] * f, 5)}
        elif d["kind"] in self.RINGS:
            ang = self._ring_angle(ray, d["o0"], self.RINGS[d["kind"]][0])
            if ang is None:
                return
            d["cum"] += (ang - d["last"] + math.pi) % (2 * math.pi) - math.pi
            d["last"] = ang
            key = self.RINGS[d["kind"]][1]
            vals = {key: round(d["v0"][key] + d["sign"] * math.degrees(d["cum"]), 3)}
        elif d["kind"] in ("sx", "sy"):
            s = self._on_axis(ray, d["o0"], d["a"])
            if s is None:
                return
            f = max(0.01, s / d["start"])
            vals = {"scale": d["v0"]["scale"], "scale_y": d["v0"]["scale_y"]}
            key = "scale" if d["kind"] == "sx" else "scale_y"
            vals[key] = round(vals[key] * f, 5)
        elif d["kind"] == "plane" or d["kind"] in self.PLANES:
            q = self._in_plane(ray, d["o0"], d["n"])
            if q is None:
                return
            vals = self._moved(d["v0"], q - d["start"], d["kind"] if d["kind"] in self.PLANES else "xyz")
        else:
            s = self._on_axis(ray, d["o0"], d["a"])
            if s is None:
                return
            vals = self._moved(d["v0"], d["a"] * (s - d["start"]), d["kind"])
        d["moved"] = True
        self._emit_live(d["b"], vals)

    def drag_end(self):
        d, self.drag = self.drag, None
        self._end_live(d["b"], d["moved"])

    # -- G / R / S: the plane follows the pointer ------------------------------------------------------------------------------
    def modal_begin(self, kind):
        b = self.selected()
        if b is None:
            return
        pos = QPointF(self.p.mapFromGlobal(QCursor.pos()))
        v0 = self.values(b)
        self.modal = {"kind": kind, "b": b, "v0": v0, "o0": self.origin(v0), "m0": pos, "axis": None}
        self._modal_anchor()
        self.p.setCursor(Qt.SizeAllCursor)
        self.pointer = pos
        self.p.update()

    def _modal_anchor(self):
        """Where the line of sight met the plane's axis (or the picture's plane) when the move began - what the move is measured from."""
        m = self.modal
        ray = self._ray(m["m0"])
        if m["axis"] and len(m["axis"]) == 1:
            m["start"] = self._on_axis(ray, m["o0"], np.array(self.AXES[m["axis"]]))
        else:
            m["start"] = self._in_plane(ray, m["o0"], self._modal_normal())

    def _modal_normal(self):
        """The normal of the plane a G without a single axis moves in: the two held axes', else the picture's."""
        axis = self.modal["axis"]
        return np.array(self.AXES[self.PLANES[axis]]) if axis else self.seen().axes[2]

    def _typed_vals(self):
        """The edit that the number typed while G / R / S is on makes (None for none yet): G the move in the numbers of the fields along the held axis
        (X without one), R the degrees, S the factor."""
        m = self.modal
        try:
            num = float(m["typed"])
        except ValueError:
            return None
        v0, kind = m["v0"], m["kind"]
        if kind == "move":
            return {a: round(v0[a] + num, 5) for a in (m["axis"] or "x")}
        if kind == "rotate":
            key = {"x": "rot_x", "y": "rot_y"}.get(m["axis"], "rotation")
            return {key: round(v0[key] + num, 3)}
        return self._scaled(v0, num)

    def _scaled(self, v0, f):
        """S by the factor f: both ways, or only the one of a held X or Y."""
        axis = self.modal["axis"]
        return {"scale": round(v0["scale"] * (f if axis != "y" else 1.0), 5), "scale_y": round(v0["scale_y"] * (f if axis != "x" else 1.0), 5)}

    def modal_move(self, pos):
        m = self.modal
        m["pos"] = pos
        if m.get("typed"):                                       # (a typed number rules, not the pointer)
            vals = self._typed_vals()
            if vals is not None:
                m["moved"] = True
                self._emit_live(m["b"], vals)
            return
        ray = self._ray(pos)
        v0, kind = m["v0"], m["kind"]
        if kind == "move":
            if m["start"] is None:
                return
            if m["axis"] and len(m["axis"]) == 1:
                s = self._on_axis(ray, m["o0"], np.array(self.AXES[m["axis"]]))
                if s is None:
                    return
                vals = self._moved(v0, np.array(self.AXES[m["axis"]]) * (s - m["start"]), m["axis"])
            else:
                q = self._in_plane(ray, m["o0"], self._modal_normal())
                if q is None:
                    return
                vals = self._moved(v0, q - m["start"], m["axis"] or "xyz")
        elif kind == "rotate":
            key = {"x": "rot_x", "y": "rot_y"}.get(m["axis"], "rotation")
            vals = {key: round(v0[key] + (pos.x() - m["m0"].x()) * 0.5, 3)}
        else:
            vals = self._scaled(v0, max(0.01, 1.0 + (pos.x() - m["m0"].x()) / 200.0))
        m["moved"] = True
        self._emit_live(m["b"], vals)

    def modal_key(self, e, act):
        """A key while G / R / S is on; True when it takes it."""
        k = e.key()
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        if k == Qt.Key_Escape:
            if act:
                self.modal_end(False)
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter):
            if act:
                self.modal_end(True)
            return True
        text = {Qt.Key_Period: ".", Qt.Key_Minus: "-"}.get(k, str(k - Qt.Key_0) if Qt.Key_0 <= k <= Qt.Key_9 else None)
        if text is not None or k == Qt.Key_Backspace:
            if act:
                m = self.modal
                typed = m.get("typed", "")
                if text is None:
                    typed = typed[:-1]
                elif text == "-":
                    typed = typed[1:] if typed.startswith("-") else "-" + typed
                else:
                    typed += text
                m["typed"] = typed
                if not typed:                                     # (all rubbed out: the pointer again from where it is)
                    self.live.pop(m["b"].clip["id"], None)
                    self.p.grabCancelled.emit()
                    m["m0"] = m.get("pos", m["m0"])
                    self._modal_anchor()
                else:
                    self.modal_move(m.get("pos", m["m0"]))
                self.p.update()
            return True
        axis = {Qt.Key_X: "x", Qt.Key_Y: "y", Qt.Key_Z: "z"}.get(k)
        if axis:
            if act:
                m = self.modal
                if e.modifiers() & Qt.ShiftModifier and m["kind"] != "rotate":          # (Shift: all but that one)
                    axis = next(pair for pair, left in self.PLANES.items() if left == axis)
                m["axis"] = None if m["axis"] == axis else axis
                if self.live.get(m["b"].clip["id"]):                 # (the other way of moving starts again from where it began)
                    self.live.pop(m["b"].clip["id"], None)
                    self.p.grabCancelled.emit()
                self._modal_anchor()
                if m.get("typed"):
                    self.modal_move(m.get("pos", m["m0"]))
                self.p.update()
            return True
        return False

    def modal_end(self, keep):
        m, self.modal = self.modal, None
        self.p.unsetCursor()
        self.lit = None
        self._end_live(m["b"], keep and m.get("moved", False))

    # -- painting -------------------------------------------------------------------------------------------------------------
    def _under(self, kind, key=None):
        return self.lit is not None and self.lit[:2] == (kind, key)

    def paint(self, p, k):
        """The grid, axes, camera and planes over the picture. p: a painter in canvas px, k canvas px per screen px."""
        if self.cam is None:
            self.start()
        if self.through:
            return
        self.lit = None if self.busy() or self.pointer is None else self.target_at(self.pointer)    # (the view or the planes may have moved under it)
        seen = self.seen()
        s = self.p.H / 2.0

        def line(a, b, color, width=1.0):
            seg = seen.segment(a, b)
            if seg is not None:
                p.setPen(QPen(color, width * k))
                p.drawLine(QPointF(*seg[0]), QPointF(*seg[1]))
        r = GRID * GRID_N * s
        for i in range(-GRID_N, GRID_N + 1):
            o = i * GRID * s
            if i:
                line((o, 0, -r), (o, 0, r), GRID_COLOR)
                line((-r, 0, o), (r, 0, o), GRID_COLOR)
        line((-r, 0, 0), (r, 0, 0), RED, 1.5)
        line((0, 0, -r), (0, 0, r), BLUE, 1.5)
        line((0, -r * 0.5, 0), (0, r * 0.5, 0), GREEN, 1.5)
        self._paint_camera(p, k, seen)
        for cid, pts in self.plane_corners().items():
            chosen = cid in self.p.selected_ids
            color, width = (SELECTED_COLOR, 2.0) if chosen else (PLANE_COLOR, 1.25)
            under = self._under("clip", cid) or self._under("body", cid)
            if under:
                color, width = (HOVER_COLOR if chosen else HOVER_PLANE), 3.0
            scr = [seen.point(q) for q in pts]
            if any(q is None for q in scr):                     # (a corner is behind the view: only the lines in front)
                for i in range(4):
                    line(pts[i], pts[(i + 1) % 4], color, width)
                continue
            p.setPen(QPen(color, width * k))
            p.setBrush(QColor(255, 170, 40, 55 if under else 30) if chosen else QColor(255, 255, 255, 28) if under else Qt.NoBrush)
            p.drawPolygon(QPolygonF([QPointF(*q) for q in scr]))
            p.setBrush(Qt.NoBrush)
        self._paint_lights(p, k, seen)
        self._paint_particles(p, k, seen)
        self._paint_arrows(p, k, seen)
        self._paint_readout(p, k)
        self._paint_view_name(p, k)

    def _paint_view_name(self, p, k):
        """The view's name in the top left corner, as Blender's."""
        text = self.view_name()
        if not text:
            return
        p.save()
        f = p.font()
        f.setPixelSize(max(1, round(13 * k)))
        p.setFont(f)
        at = self._canvas(QPointF(10, 8))
        p.setPen(QColor(230, 230, 230))
        p.drawText(QRectF(at.x(), at.y(), 400 * k, 22 * k), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.restore()

    # -- a particle system's emitter ------------------------------------------------------------------------------------------
    def particle(self):
        """(box, effect with the edit being dragged in it) of the selected particle object, or None."""
        b = self.selected()
        if b is None or isinstance(b, CamThing) or self.through:
            return None
        e = gizmos.particle_effect(b.clip)
        if e is None:
            return None
        e["params"] = dict(e["params"], **self.plive)
        return b, e

    def _frame(self, b):
        """(where the plane's middle is, its turn) in the world, with what is being dragged on it."""
        tf = dict(b.clip["transform"], **self.live.get(b.clip["id"], {}))
        t = project.stepped(b.clip, b.t)
        W, H, s = self.p.W, self.p.H, self.p.H / 2.0
        o = np.array([camera._v(tf, "x", 0.0, t) * W / 2.0, -camera._v(tf, "y", 0.0, t) * s, camera._v(tf, "z", 0.0, t) * s])
        return o, camera._rot(camera._v(tf, "rot_x", 0.0, t), camera._v(tf, "rot_y", 0.0, t), camera._v(tf, "rotation", 0.0, t))

    @staticmethod
    def _pv(e, t, name, default=0.0):
        v, par = gizmos._value(e, fx.def_of(e), name, t)
        if v is not None and par.type == "menu":
            v = fx.menu_index(par, v)
        return default if v is None else float(v)

    def emitter_loops(self, e, t):
        """The emitter's shape as lines in the plane's own space (u, v, w): [(points, closed)], and the points the two faces of a thick one join at."""
        W, H = self.p.W, self.p.H
        K = H / 1080.0
        pv = lambda n, d=0.0: self._pv(e, t, n, d)
        deep = bool(pv("depth_on"))
        c = np.array([(pv("origin_x", 0.5) - 0.5) * W, (pv("origin_y", 0.5) - 0.5) * H, pv("origin_z") * K if deep else 0.0])
        kind, w, h = int(pv("emitter")), pv("ewidth") * K, pv("eheight") * K
        a = math.radians(pv("erot"))
        ax, ay = np.array([math.cos(a), math.sin(a), 0.0]), np.array([-math.sin(a), math.cos(a), 0.0])
        circle = lambda r, x, y: [c + (x * math.cos(i * math.pi / 12) + y * math.sin(i * math.pi / 12)) * r for i in range(24)]
        ex, ey, ez = np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
        if kind == 0:
            r = 0.04 * H
            return [([c - ax * r, c + ax * r], False), ([c - ay * r, c + ay * r], False)], []
        if kind == 1:
            face = [c - ax * w / 2, c + ax * w / 2]
            closed = False
        elif kind == 2:
            face, closed = circle(w / 2, ax, ay), True
        elif kind == 3:
            face = [c + ax * sx * w / 2 + ay * sy * h / 2 for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            closed = True
        elif kind == 5:
            return [(circle(w / 2, ex, ey), True), (circle(w / 2, ex, ez), True), (circle(w / 2, ey, ez), True)], []
        else:
            return [], []
        th = pv("ethick") * K / 2 if deep else 0.0
        if th <= 0:
            return [(face, closed)], []
        n = np.array([0.0, 0.0, th])
        step = max(1, len(face) // 4)
        return [([q - n for q in face], closed), ([q + n for q in face], closed)], [(q - n, q + n) for q in face[::step]]

    def phandles(self):
        """[(handle, its place in the world)] of the selected particle system: those of the picture's own handles that are about the emitter
        and the motion (the plane's x, y, z places it), and its thickness (a handle on the plane's normal: dict kind "thick")."""
        got = self.particle()
        if got is None:
            return []
        b, e = got
        o, r = self._frame(b)
        t = b.t
        out = []
        for h in gizmos.handles(e, t, self.p.W, self.p.H):
            if h["id"] in PARTICLE_HANDLES:
                out.append((h, o + r @ np.array([h["local"][0], h["local"][1], 0.0])))
        if self._pv(e, t, "depth_on") and int(self._pv(e, t, "emitter")) in (1, 2, 3):
            K = self.p.H / 1080.0
            W, H = self.p.W, self.p.H
            c = np.array([(self._pv(e, t, "origin_x", 0.5) - 0.5) * W, (self._pv(e, t, "origin_y", 0.5) - 0.5) * H, self._pv(e, t, "origin_z") * K])
            reach = max(self._pv(e, t, "ethick") * K / 2, 0.1 * H)
            out.append(({"kind": "thick", "id": "ethick", "style": "square", "label": tr("厚度"), "centre": c}, o + r @ (c + np.array([0, 0, reach]))))
        return out

    def hit_phandle(self, pos):
        """The particle system's handle the pointer is on, or None."""
        if self.through or self.particle() is None:
            return None
        seen, k = self.seen(), self.p._k()
        m = self._canvas(pos)
        best = None
        for h, wp in self.phandles():
            q = seen.point(wp)
            d = None if q is None else math.hypot(q[0] - m.x(), q[1] - m.y())
            if d is not None and d <= 9 * k and (best is None or d < best[0]):
                best = (d, h)
        return None if best is None else best[1]

    def start_phandle(self, pos):
        """A press on a handle of the particle system starts its drag; True when it did."""
        h = self.hit_phandle(pos)
        if h is None:
            return False
        self.pdrag = {"h": h, "b": self.particle()[0], "state": {}, "moved": False, "vals": None}
        return True

    def phandle_move(self, pos, free):
        self.pointer = pos
        d = self.pdrag
        b, h = d["b"], d["h"]
        o, r = self._frame(b)
        ray = self._ray(pos)
        K = self.p.H / 1080.0
        if h["kind"] == "thick":
            c = o + r @ h["centre"]
            s = self._on_axis(ray, c, r[:, 2])
            if s is None:
                return
            vals = {"ethick": round(min(4000.0, abs(s) * 2 / K), 1)}
        else:
            q = self._in_plane(ray, o, r[:, 2])
            if q is None:
                return
            u, v, _w = r.T @ (q - o)
            vals = h["apply"]((float(u), float(v)), d["state"], not free)
        d["moved"], d["vals"] = True, vals
        self.plive = dict(self.plive, **vals)
        self.p.paramsLive.emit(b.clip["id"], "asset", {assets.PT + k: v for k, v in vals.items()})
        self.p.update()

    def phandle_end(self):
        d, self.pdrag = self.pdrag, None
        vals, self.plive = self.plive, {}
        if d["moved"] and vals:
            self.p.paramsCommitted.emit(d["b"].clip["id"], "asset", {assets.PT + k: v for k, v in vals.items()})
        self.p.update()

    def _paint_particles(self, p, k, seen):
        """The emitter as lines in the plane's space and the particle system's handles (orange)."""
        got = self.particle()
        if got is None or self.modal is not None:
            return
        b, e = got
        o, r = self._frame(b)
        loops, links = self.emitter_loops(e, b.t)
        world = lambda q: o + r @ q
        p.setPen(QPen(PARTICLE_COLOR, 1.25 * k))
        p.setBrush(Qt.NoBrush)

        def line(a, c):
            seg = seen.segment(world(a), world(c))
            if seg is not None:
                p.drawLine(QPointF(*seg[0]), QPointF(*seg[1]))
        for pts, closed in loops:
            for i in range(len(pts) - 1 + (1 if closed else 0)):
                line(pts[i], pts[(i + 1) % len(pts)])
        for a, c in links:
            line(a, c)
        for h, wp in self.phandles():
            at = seen.point(wp)
            if at is None:
                continue
            frm = h.get("from") if h["kind"] != "thick" else None
            base = seen.point(o + r @ np.array([frm[0], frm[1], 0.0])) if frm is not None else (
                seen.point(o + r @ h["centre"]) if h["kind"] == "thick" else None)
            if base is not None:
                p.setPen(QPen(PARTICLE_COLOR, 1.0 * k, Qt.DashLine))
                p.drawLine(QPointF(*base), QPointF(*at))
            held = self.pdrag["h"]["id"] if self.pdrag else self.lit[1] if self.lit and self.lit[0] == "emitter" else None
            lit = h["id"] == held
            if self.pdrag and not lit:
                continue
            p.setPen(QPen(QColor(30, 30, 30), 1.0 * k))
            p.setBrush(HOVER_COLOR if lit else PARTICLE_COLOR)
            sz = (6.5 if lit else 4.5) * k
            if h.get("style") in ("round", "arrow", "cross"):
                p.drawEllipse(QPointF(*at), sz, sz)
            else:
                p.drawRect(QRectF(at[0] - sz, at[1] - sz, 2 * sz, 2 * sz))
            p.setBrush(Qt.NoBrush)

    def held(self):
        """The handle being dragged ("body" a drag of the plane itself, "free" a G with no axis held), or None."""
        if self.drag is not None:
            return "body" if self.drag["kind"] == "plane" else self.drag["kind"]
        if self.modal is not None:
            axis, kind = self.modal["axis"], self.modal["kind"]
            if kind == "move":
                return axis or "free"
            if kind == "rotate":
                return "r" + (axis if axis in ("x", "y") else "z")
            return "s" + axis if axis in ("x", "y") else "su"
        return None

    def _paint_arrows(self, p, k, seen):
        """The handles of the selected plane: arrows (X red, Y green, Z blue), the two-axis squares, scale boxes, rings and the middle. The one
        under the pointer is lit; while one is dragged (or G / R / S is on) it alone is drawn, with its axes' lines and where it began."""
        b = self.selected()
        if b is None or self.pdrag is not None:
            return
        o = self.origin(self.values(b))
        mid = seen.point(o)
        if mid is None:
            return
        m0 = QPointF(*mid)
        held = self.held()
        hot = held or (self.lit[1] if self.lit and self.lit[0] == "handle" else None)
        shown = lambda name: held is None or held == name
        n = self.arrow_length(seen, o, k)
        scalable = not isinstance(b, CamThing) and not marker(b.clip)
        if held is not None:
            self._paint_held(p, k, seen, o, held)
        if not isinstance(b, CamThing):
            for name, (axis, _key, _u) in self.RINGS.items():
                if not shown(name):
                    continue
                col = QColor(HOVER_COLOR if hot == name else self.COLORS[axis])
                col.setAlpha(255 if hot == name else 150)
                p.setPen(QPen(col, (3.5 if hot == name else 1.5) * k))
                pts = self.ring_points(o, axis, n * self.RING_AT)
                for a, c in zip(pts, pts[1:]):
                    seg = seen.segment(a, c)
                    if seg is not None:
                        p.drawLine(QPointF(*seg[0]), QPointF(*seg[1]))
        for name, pts in self.plane_squares(seen, o, k).items():
            if not shown(name):
                continue
            base = self.COLORS[self.PLANES[name]]
            fill = QColor(HOVER_COLOR if hot == name else base)
            fill.setAlpha(220 if hot == name else 100)
            p.setPen(QPen(HOVER_COLOR if hot == name else base, (2.5 if hot == name else 1.25) * k))
            p.setBrush(fill)
            p.drawPolygon(QPolygonF([QPointF(*q) for q in pts]))
        for name, (_tip, at) in self.arrows(seen, o, k).items():
            if at is None or not shown(name):
                continue
            color = HOVER_COLOR if hot == name else self.COLORS[name]
            big = 1.35 if hot == name else 1.0
            tip = QPointF(*at)
            p.setPen(QPen(color, 2.0 * big * big * k))
            p.drawLine(m0, tip)
            p.setPen(QPen(color, 1.0 * k))
            p.setBrush(color)
            dx, dy = tip.x() - m0.x(), tip.y() - m0.y()
            ln = math.hypot(dx, dy) or 1.0
            ux, uy = dx / ln, dy / ln
            h, w = 14 * big * k, 5 * big * k                         # (the arrow's head)
            base = QPointF(tip.x() - ux * h, tip.y() - uy * h)
            p.drawPolygon(QPolygonF([QPointF(tip.x() + ux * 4 * k, tip.y() + uy * 4 * k),
                                     QPointF(base.x() - uy * w, base.y() + ux * w),
                                     QPointF(base.x() + uy * w, base.y() - ux * w)]))
        if scalable:                                                 # (the boxes scale: along X, along Y; the middle both)
            for name, axis in (("sx", "x"), ("sy", "y")):
                at = seen.point(o + np.array(self.AXES[axis]) * n * self.BOX_AT)
                if at is not None and shown(name):
                    sz = (6.5 if hot == name else 4.5) * k
                    p.setPen(QPen(QColor(30, 30, 30), 1.0 * k))
                    p.setBrush(HOVER_COLOR if hot == name else self.COLORS[axis])
                    p.drawRect(QRectF(at[0] - sz, at[1] - sz, 2 * sz, 2 * sz))
            if shown("su"):
                sz = (7 if hot == "su" else 5) * k
                p.setPen(QPen(QColor(30, 30, 30), 1.0 * k))
                p.setBrush(HOVER_COLOR if hot == "su" else QColor(235, 235, 235))
                p.drawRect(QRectF(m0.x() - sz, m0.y() - sz, 2 * sz, 2 * sz))
        else:
            r = (8 if hot == "plane" else 6) * k
            p.setPen(QPen(HOVER_COLOR if hot == "plane" else QColor(255, 255, 255), 1.5 * k))
            p.setBrush(QColor(255, 245, 140, 200) if hot == "plane" else QColor(255, 255, 255, 90))
            p.drawEllipse(m0, r, r)
        p.setBrush(Qt.NoBrush)

    def _paint_held(self, p, k, seen, o, held):
        """Under the handle being dragged: the long lines of the axes it is held to, where the plane's middle was, and for a turn or an
        all-round scale a line to the pointer."""
        d = self.drag or self.modal
        o0 = d["o0"] if "o0" in d else self.origin(d["v0"])
        start = seen.point(o0)
        turn = held in self.RINGS
        scale = held in ("sx", "sy", "su")
        axes = self.RINGS[held][0] if turn else held[1:] if scale and held != "su" else held if held == "free" or set(held) <= set("xyz") else ""
        if held != "free":
            for a in axes:
                v = np.array(self.AXES[a])
                seg = seen.segment(o0 - v * self.p.H * 6, o0 + v * self.p.H * 6)
                if seg is not None:
                    p.setPen(QPen(self.COLORS[a], 1.25 * k))
                    p.drawLine(QPointF(*seg[0]), QPointF(*seg[1]))
        if start is None:
            return
        if not turn and not scale:                               # (a move: from where to where)
            at = seen.point(o)
            p.setPen(QPen(HOVER_PLANE, 1.0 * k, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(*start), 5 * k, 5 * k)
            if at is not None:
                p.drawLine(QPointF(*start), QPointF(*at))
        elif self.pointer is not None and (turn or held == "su"):
            p.setPen(QPen(HOVER_PLANE, 1.0 * k, Qt.DashLine))
            p.drawLine(QPointF(*start), self._canvas(self.pointer))

    def readout(self):
        """What is being done and its numbers now, as a line of text ("" when nothing is dragged)."""
        if self.pdrag is not None:
            h = self.pdrag["h"]
            nums = "  ".join(f"{v:g}" for v in self.plive.values() if isinstance(v, (int, float)))
            return f"{h.get('label') or ''}  {nums}".strip()
        d = self.drag or self.modal
        if d is None:                                            # (the emitter's handles look alike: the one under the pointer is named)
            return self.lit[2].get("label") or "" if self.lit and self.lit[0] == "emitter" else ""
        held, v0 = self.held(), d["v0"]
        now = dict(v0, **self.live.get(d["b"].clip["id"], {}))
        if held in self.RINGS:
            axis, key, _u = self.RINGS[held]
            text = f"{tr('旋轉')} {axis.upper()}  {now[key] - v0[key]:+.1f}°"
        elif held in ("sx", "sy", "su"):
            parts = [("X", "scale"), ("Y", "scale_y")]
            parts = [parts[0]] if held == "sx" else [parts[1]] if held == "sy" else parts
            text = f"{tr('縮放')}  " + "  ".join(f"{a} ×{now[key] / (v0[key] or 1.0):.3f}" for a, key in parts)
        else:
            axes = held if set(held) <= set("xyz") else "xyz"
            text = f"{tr('移動')}  " + "  ".join(f"{a.upper()} {now[a] - v0[a]:+.3f}" for a in axes)
        if self.modal is not None and self.modal.get("typed"):
            text += f"   [{self.modal['typed']}]"
        return text

    def _paint_readout(self, p, k):
        """The readout, beside the pointer."""
        text = self.readout()
        if not text or self.pointer is None:
            return
        p.save()
        f = p.font()
        f.setPixelSize(max(1, round(13 * k)))
        p.setFont(f)
        w, h = p.fontMetrics().horizontalAdvance(text) + 14 * k, 22 * k
        m = self._canvas(self.pointer)
        left, top = self._canvas(QPointF(0, 0)), self._canvas(QPointF(self.p.width(), self.p.height()))
        x = m.x() + 18 * k if m.x() + 18 * k + w <= top.x() else m.x() - 18 * k - w
        y = m.y() + 18 * k if m.y() + 18 * k + h <= top.y() else m.y() - 18 * k - h
        box = QRectF(max(x, left.x()), max(y, left.y()), w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 20, 24, 215))
        p.drawRoundedRect(box, 4 * k, 4 * k)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignCenter, text)
        p.restore()

    def _paint_camera(self, p, k, seen):
        real = self.scene_camera()
        if not camera.on(real):
            return
        c, corners, tg = camera.frustum(real, self.time(), self.p.W, self.p.H)

        obj = self.active_object()
        color = SELECTED_COLOR if self.sel_cam == "camera" or (obj is not None and obj["id"] in self.p.selected_ids) else CAMERA_COLOR

        under = self._under("camera")
        if under:
            color = HOVER_COLOR

        def line(a, b, width=2.75 if under else 1.25):
            seg = seen.segment(a, b)
            if seg is not None:
                p.setPen(QPen(color, width * k))
                p.drawLine(QPointF(*seg[0]), QPointF(*seg[1]))
        for q in corners:
            line(c, q)
        for i in range(4):
            line(corners[i], corners[(i + 1) % 4])
        if self.has_target():
            line(c, tg, 0.8)
        top = (corners[0] + corners[1]) / 2.0 + (corners[0] - corners[3]) * 0.5       # (a triangle on the picture's top: which way is up)
        line(corners[0], top)
        line(corners[1], top)
        at = seen.point(tg) if self.has_target() else None
        if at is not None:
            aim = self._under("target")
            p.setPen(QPen(HOVER_COLOR if aim else SELECTED_COLOR if self.sel_cam == "target" else CAMERA_COLOR, (3.0 if aim else 1.5) * k))
            p.drawEllipse(QPointF(*at), (7 if aim else 5) * k, (7 if aim else 5) * k)
