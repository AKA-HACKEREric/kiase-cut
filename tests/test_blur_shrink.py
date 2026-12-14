"""模糊 works a big blur out on a smaller picture (@shrink, fx.Engine.shrink_of): the result is what the full-size passes give
(to a fraction of an 8-bit step where those read every pixel), with the edges as they were - the edge going on, 延伸邊界,
線性光, a node effect's 延伸範圍 - and closer to a blur that reads every pixel than the taps a stride apart were."""
import math
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kiasecut import fx  # noqa: E402

W, H = 320, 200


def picture():
    """Discs, thin lines, single pixels and noise: what taps far apart miss."""
    rng = np.random.default_rng(2)
    img = np.zeros((H, W, 4), np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    for _ in range(10):
        cx, cy, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(3, 40)
        img[(xx - cx) ** 2 + (yy - cy) ** 2 < r * r, :3] = rng.random(3)
    img[60:62, :, :3] = 1.0
    img[:, 150:151, :3] = 1.0
    img[::7, ::5, 1] = 1.0
    img[..., :3] += rng.random((H, W, 3)).astype(np.float32) * 0.2
    img[..., 3] = 1.0
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def convolved(rgba, size, fast=False, extend=False):
    """A Gaussian of `size` over rgba with every pixel read (the filter's weights: exp(-4.5 t^2) out to ceil(size))."""
    a = rgba.astype(np.float64) / 255
    n = math.ceil(size * (1.5 if fast else 1.0))
    weights = np.exp(-4.5 * (np.arange(-n, n + 1) / size) ** 2)
    weights /= weights.sum()
    for axis in (1, 0):
        pad = [(0, 0)] * 3
        pad[axis] = (n, n)
        padded = np.pad(a, pad, mode="constant" if extend else "edge")
        out = np.zeros_like(a)
        for k, wk in enumerate(weights):
            out += wk * (padded[:, k:k + W] if axis == 1 else padded[k:k + H])
        a = out
    return a


class BlurShrinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.eng = fx.Engine()
        except fx.FilterError as exc:
            raise unittest.SkipTest(str(exc))
        cls.d = fx.get("builtin:blur")
        cls.rgba = picture()

    def values(self, **given):
        vals = {p.name: fx.uniform_value(p, None, 0) for p in self.d.params}
        vals.update(given)
        return vals

    def draw(self, shrink=True, unit=1.0, overscan=None, **given):
        kept = fx.Engine.shrink_of
        with self.eng.ctx:
            src = self.eng.ctx.texture((W, H), 4, self.rgba.tobytes())
            src.repeat_x = src.repeat_y = False
            dst = self.eng.ctx.texture((W, H), 4, dtype="f4")
            fbo = self.eng.ctx.framebuffer([dst])
            try:
                if not shrink:
                    fx.Engine.shrink_of = staticmethod(lambda *a, **k: 0)
                self.eng.overscan = overscan
                self.eng.run_outputs(self.d, self.values(**given), src, W, H, [(0, (dst, fbo))], unit=unit)
                return np.frombuffer(dst.read(), np.float32).reshape(H, W, 4).astype(np.float64)
            finally:
                fx.Engine.shrink_of = staticmethod(kept)
                self.eng.overscan = None
                for x in (fbo, dst, src):
                    x.release()

    def test_how_much_a_blur_is_shrunk(self):
        self.assertIsNone(self.d.error)
        q = lambda unit=1.0, w=1920, h=1080, sources=(), **given: fx.Engine.shrink_of(self.d, self.values(**given), w, h, unit, sources)
        self.assertEqual(q(radius=10.0), 0)
        self.assertEqual(q(radius=63.0), 0)
        self.assertEqual(q(radius=64.0), 1)                                # (a reach of 64 px: 32 of the halved picture's)
        self.assertEqual(q(radius=300.0), 3)
        self.assertEqual(q(radius=300.0, kind=5), 3)                       # (快速高斯 reaches 450)
        self.assertEqual(q(radius=1000.0, kind=5), 5)
        self.assertEqual(q(radius=300.0, link_xy=False, radius_y=0.0), 0)  # (one axis alone: the other stays as sharp as it is)
        self.assertEqual(q(radius=300.0, link_xy=False, radius_y=70.0), 1)
        self.assertEqual(q(radius=300.0, separable=False), 0)
        self.assertEqual(q(radius=300.0, mirror=True), 0)
        self.assertEqual(q(radius=300.0, sources={"radius": None}), 0)     # (read from a picture: not one size)
        self.assertEqual(q(radius=300.0, unit=0.25, w=480, h=270), 3)      # (halvings of the canvas: a preview a quarter its size is half as big again)
        self.assertEqual(q(radius=100.0, unit=0.25, w=480, h=270), 0)      # (... and no bigger than the canvas halved once: nothing to gain)
        self.assertEqual(q(radius=300.0, unit=1.0, w=40, h=30), 1)         # (never down to a few pixels: 20 x 15, not 5 x 3)

    def test_it_is_the_blur_that_reads_every_pixel(self):
        for given in (dict(radius=90.0), dict(radius=90.0, extend=True), dict(radius=75.0, kind=1), dict(radius=64.0, kind=5),
                      dict(radius=80.0, link_xy=False, radius_y=66.0), dict(radius=90.0, linear_light=True),
                      dict(radius=90.0, limit=True)):
            whole, small = self.draw(shrink=False, **given), self.draw(**given)
            self.assertLess(np.abs(whole - small).max() * 255, 1.0, given)
            self.assertGreater(np.abs(whole - self.rgba / 255.0).mean(), 0.02, given)        # (and it is a blur)

    def test_a_node_effects_margin(self):
        ov = (0.5, 0.5, 0.25, 0.25)                                        # (延伸範圍: the frame is the middle half of the picture)
        for given in (dict(radius=45.0), dict(radius=45.0, extend=True)):
            whole = self.draw(shrink=False, overscan=(ov, ov), **given)
            small = self.draw(overscan=(ov, ov), **given)
            self.assertLess(np.abs(whole - small).max() * 255, 1.0, given)

    def test_a_big_blur_is_closer_to_every_pixel_read_than_taps_a_stride_apart(self):
        for size, fast, extend in ((150.0, False, False), (300.0, True, False), (300.0, True, True)):
            want = convolved(self.rgba, size, fast, extend)
            given = dict(radius=size, kind=5 if fast else 4, extend=extend)
            small = np.abs(self.draw(**given) - want).max() * 255
            apart = np.abs(self.draw(shrink=False, **given) - want).max() * 255
            self.assertLess(small, 4.0, given)                             # (of 255; on a picture this small - 40 x 25 after shrinking)
            self.assertLess(small, apart, given)


if __name__ == "__main__":
    unittest.main()
