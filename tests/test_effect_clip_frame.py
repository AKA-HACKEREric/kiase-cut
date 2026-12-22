"""Effects that work round a point of the picture (a glare's ghosts, a bulge's centre, a mirror, a vignette...) take it on the clip's
own frame when they are on a clip - where the preview's handles are -, not on the canvas: a clip moved or made smaller carries its
effect with it (fx's obj_uv / frame_uv, Engine.place). Both renderers."""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, glrender, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 320, 180
PROBE = """// @filter probe
vec4 effect(vec2 uv) { return vec4(obj_uv(uv), 0.0, 1.0) * src(uv).a; }
"""


def pixels(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(H, W, 4).astype(np.float64)


class ClipFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.probe = os.path.join(cls.dir, "probe.glsl")
        with open(cls.probe, "w", encoding="utf-8") as f:
            f.write(PROBE)
        im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor("#ffffff"))
        cls.white = os.path.join(cls.dir, "white.png")
        im.save(cls.white)
        im.fill(QColor("#202020"))                     # dark, a bright dot left of its middle, a white left edge
        p = QPainter(im)
        p.fillRect(0, 0, 40, H, QColor("#c0c0c0"))
        p.setBrush(QColor("#ffffff"))
        p.setPen(QColor("#ffffff"))
        p.drawEllipse(90, 80, 20, 20)
        p.end()
        cls.dot = os.path.join(cls.dir, "dot.png")
        im.save(cls.dot)
        im.fill(QColor("#000000"))                     # black, a bright dot in its middle
        p = QPainter(im)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QColor("#ffffff"))
        p.drawEllipse(150, 80, 20, 20)
        p.end()
        cls.middle = os.path.join(cls.dir, "middle.png")
        im.save(cls.middle)
        try:
            fx.Engine()
            cls.fx = True
        except Exception:
            cls.fx = False

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        if not self.fx:
            self.skipTest("no OpenGL for filters")

    def renderers(self):
        return [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else [])

    def view(self, path, effects, x=0.0, y=0.0, scale=1.0):
        c = clip("c", 0, 2 * S)
        c["media"] = {"path": path, "width": W, "height": H}
        c["transform"].update(x=x, y=y, scale=scale)
        c["effects"] = effects
        return {"width": W, "height": H, "fps": 30, "duration_us": 2 * S, "compounds": {},
                "tracks": [{"id": "t0", "kind": "video", "name": "v", "clips": [c]}]}

    def test_the_clip_frame_a_filter_is_told(self):
        for r in self.renderers():
            with self.subTest(renderer=type(r).__name__):
                img = r.render(self.view(self.white, [{"id": "e", "filter": self.probe, "params": {}}], x=0.5, y=-0.3, scale=0.25), 0, W, H)
                q = QColor(img.pixel(240, 117))           # (the clip's middle: x 0.5 is half the canvas's half width to the right, y down)
                self.assertAlmostEqual(q.red() / 255, 0.5, delta=0.03)
                self.assertAlmostEqual(q.green() / 255, 0.5, delta=0.03)
                q = QColor(img.pixel(240 - 18, 117 - 10))     # (18 px left of the middle of the clip, 80 x 45 px)
                self.assertAlmostEqual(q.red() / 255, 0.5 - 18 / 80, delta=0.03)
                img = r.render(self.view(self.white, [{"id": "e", "filter": self.probe, "params": {}}]), 0, W, H)
                q = QColor(img.pixel(80, 45))                 # (a clip that fills the canvas: the canvas's own)
                self.assertAlmostEqual(q.red() / 255, 0.25, delta=0.01)
                self.assertAlmostEqual(q.green() / 255, 0.25, delta=0.01)

    def moved_like_the_clip(self, effects, tol=0.5):
        """The effect's result on a clip moved 48 px to the right is the one on it in place, moved as much."""
        for r in self.renderers():
            with self.subTest(renderer=type(r).__name__, effect=effects[0]["filter"]):
                here = pixels(r.render(self.view(self.dot, effects, scale=0.5), 0, W, H))
                there = pixels(r.render(self.view(self.dot, effects, x=0.3, scale=0.5), 0, W, H))
                box = (slice(30, 150), slice(60, 210))       # (round the clip: 160 x 90 px in the middle)
                a = here[box[0], box[1]]
                b = there[box[0], slice(box[1].start + 48, box[1].stop + 48)]
                self.assertLess(np.abs(a - b).mean(), tol)

    def test_glare_ghosts_follow_the_clip(self):
        e = {"id": "e", "filter": "builtin:blender_glare", "params": {"type": "Ghosts", "threshold": 0.5, "strength": 4.0, "quality": "高"}}
        self.moved_like_the_clip([e])
        for r in self.renderers()[:1]:                      # (and the ghosts are there at all: something to follow)
            plain = pixels(r.render(self.view(self.dot, [], scale=0.5), 0, W, H))
            lit = pixels(r.render(self.view(self.dot, [e], scale=0.5), 0, W, H))
            self.assertGreater((lit - plain)[:, 160:, :3].sum(), 1000)    # (right of the middle: the dot is left of it)

    def test_sun_beams_follow_the_clip(self):
        self.moved_like_the_clip([{"id": "e", "filter": "builtin:blender_glare", "params": {"type": "Sun Beams", "threshold": 0.3, "strength": 4.0,
                                                                                            "size": 1.0, "sun_position": [0.9, 0.5], "quality": "高"}}])

    def light(self, r, params, rotation):
        """What a Glare adds round the middle of a clip with a dot in its own middle, turned by rotation degrees."""
        def shot(effects):
            v = self.view(self.middle, effects, scale=0.5)
            v["tracks"][0]["clips"][0]["transform"]["rotation"] = rotation
            return pixels(r.render(v, 0, W, H))[..., :3].sum(axis=2)
        return shot([{"id": "e", "filter": "builtin:blender_glare", "params": dict(params, threshold=0.5, strength=4.0, quality="高")}]) - shot([])

    def test_streaks_turn_with_the_clip(self):
        for r in self.renderers():
            with self.subTest(renderer=type(r).__name__):
                g = self.light(r, {"type": "Streaks", "streaks": 2, "streak_angle": 0.0}, 90.0)
                across, down = g[88:93, 100:145].sum() + g[88:93, 175:220].sum(), g[20:75, 158:163].sum() + g[105:160, 158:163].sum()
                self.assertGreater(down, 5 * across)                    # (0 deg runs along the clip: up and down once it is turned)
                g = self.light(r, {"type": "Simple Star", "diagonal": False}, 45.0)
                axes = g[88:93, 115:145].sum() + g[60:75, 158:163].sum()
                slant = sum(g[90 + k * j - 2:90 + k * j + 3, 160 + k * i - 2:160 + k * i + 3].sum() for k in range(12, 22, 3) for i, j in ((1, 1), (-1, -1)))
                self.assertGreater(slant, axes)

    def test_other_effects_round_a_point_follow_the_clip(self):
        for ref, params in (("builtin:bulge", {"center": [0.4, 0.5]}), ("builtin:swirl", {}), ("builtin:mirror", {}),
                            ("builtin:vignette", {"strength": 1.0}), ("builtin:blender_vignette", {}), ("builtin:zoom_blur", {}),
                            ("builtin:kaleidoscope", {}), ("builtin:blender_lens_distortion", {"distortion": 0.3}),
                            ("builtin:scale", {"factor": [0.5, 0.5]}), ("builtin:transform", {"rotation": 20.0}),
                            ("builtin:lens_flare", {}), ("builtin:crt", {"scanlines": 0.0, "mask": 0.0, "curvature": 1.0})):
            self.moved_like_the_clip([{"id": "e", "filter": ref, "params": params}])


if __name__ == "__main__":
    unittest.main()
