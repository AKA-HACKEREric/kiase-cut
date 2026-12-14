"""擴張／侵蝕's 閾值 (jump flooding): the passes that jump further than the picture or than the size asked for are not drawn
(@jumps, fx.Engine._skipped) and the picture is the same without them (but for a pixel or two on some cards); a preview smaller than the canvas gives the picture the
full size gives, shrunk (the flood runs in the picture's own pixels - it used to read between them and marked half the picture)."""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kiasecut import fx  # noqa: E402

REF = "builtin:nodes/dilate_erode"


def mask(w, h, k=1, seed=5):
    """A few discs on a w x h frame, drawn k times as big."""
    yy, xx = np.mgrid[0:h * k, 0:w * k]
    m = np.zeros((h * k, w * k), bool)
    rng = np.random.default_rng(seed)
    for _ in range(9):
        cx, cy, r = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(4, w / 6)
        m |= (xx / k - cx) ** 2 + (yy / k - cy) ** 2 < r * r
    rgba = np.zeros((h * k, w * k, 4), np.uint8)
    rgba[m] = 255
    rgba[..., 3] = 255
    return rgba


class DilateThresholdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.eng = fx.Engine()
        except fx.FilterError as exc:
            raise unittest.SkipTest(str(exc))
        cls.d = fx.get(REF)

    def values(self, size, falloff=0.0):
        vals = {p.name: fx.uniform_value(p, None, 0) for p in self.d.params}
        vals.update(size=size, kind=1, falloff_size=float(falloff))
        return vals

    def draw(self, rgba, size, falloff=0.0, unit=1.0):
        h, w = rgba.shape[:2]
        with self.eng.ctx:
            src = self.eng.ctx.texture((w, h), 4, rgba.tobytes())
            dst = self.eng.ctx.texture((w, h), 4, dtype="f2")
            fbo = self.eng.ctx.framebuffer([dst])
            try:
                self.eng.run_outputs(self.d, self.values(size, falloff), src, w, h, [(0, (dst, fbo))], unit=unit)
                return np.frombuffer(dst.read(), np.float16).reshape(h, w, 4)[..., 0].astype(float)
            finally:
                for x in (fbo, dst, src):
                    x.release()

    def test_the_far_jumps_are_not_drawn(self):
        self.assertIsNone(self.d.error)
        skip = fx.Engine._skipped(self.d, self.values(20), 320, 200, (320.0, 200.0), {})
        self.assertEqual(sorted(skip), [1, 2, 3, 4, 5, 6, 7])              # (128 px and more: past 4 x (20 + 2))
        skip = fx.Engine._skipped(self.d, self.values(500), 320, 200, (320.0, 200.0), {})
        self.assertEqual(sorted(skip), [1, 2, 3, 4, 5])                    # (512 px and more: the picture is 320 long)
        half = fx.Engine._skipped(self.d, self.values(20), 160, 100, (320.0, 200.0), {})
        self.assertEqual(sorted(half), [1, 2, 3, 4, 5, 6, 7, 8])           # (a preview half the size: 20 canvas px are 10 of its pixels)
        fed = fx.Engine._skipped(self.d, self.values(20), 320, 200, (320.0, 200.0), {"falloff_size": None})
        self.assertEqual(sorted(fed), [1, 2, 3, 4, 5])                     # (a number read from a picture: only the picture's length counts)
        other = dict(self.values(20), kind=0)
        self.assertNotIn(1, fx.Engine._skipped(self.d, other, 320, 200, (320.0, 200.0), {}))      # (步驟: its pass 1 is no jump)

    def test_the_picture_is_the_same_without_them(self):
        jumps = self.d.jumps
        for size, falloff in ((20, 0), (-9, 4), (60, 25), (-30, 10)):
            rgba = mask(320, 200, seed=size + 40)
            got = self.draw(rgba, size, falloff)
            self.d.jumps = None
            try:
                whole = self.draw(rgba, size, falloff)
            finally:
                self.d.jumps = jumps
            differ = int((np.abs(got - whole) > 1e-3).sum())               # (a card's own rounding can pick another nearest pixel in a place or two: software OpenGL did)
            self.assertLessEqual(differ, got.size // 1000, (size, falloff))
            self.assertTrue(0.02 < got.mean() < 0.98)

    def test_a_smaller_preview_shows_what_the_full_size_does(self):
        for k, size, falloff in ((4, 61, 0), (2, 20, 0), (3, -30, 10)):
            full = self.draw(mask(160, 120, k), size, falloff).reshape(120, k, 160, k).mean(axis=(1, 3))
            small = self.draw(mask(160, 120), size, falloff, unit=1.0 / k)
            self.assertLess(np.abs(full - small).mean(), 0.03, (k, size, falloff))     # (only the pixels the edge crosses differ; it was 0.4 - 0.5)


if __name__ == "__main__":
    unittest.main()
