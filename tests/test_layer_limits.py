"""How many times a shader goes round is never more than its parameter goes to, whatever number is linked in: an infinite one made the
graphics card stop answering (Windows then starts its driver again)."""
import math
import os
import subprocess
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kiasecut import fx  # noqa: E402

W, H = 64, 40
TALL = 16, 1000               # (of 碎片: ten thousand strips have to be as thick as a card can tell apart, a 256th of a pixel, and more)
MOST = 2 ** 31 - 1
# (filter, output, the parameter, the most it does, a little more than that, what else is set). A little: a card without the limit is done with it at once
CASES = (
    ("nodes/tex_curl", 0, "detail", 7.0, 9.0, {"gain": 1.0}),
    ("nodes/tex_curl", 1, "detail", 7.0, 9.0, {"gain": 1.0, "steps": 4}),
    ("nodes/tex_curl", 1, "steps", 64, 80, {}),
    ("nodes/tex_wave", 0, "detail", 15.0, 18.0, {"distortion": 3.0, "detail_roughness": 1.0}),
    ("nodes/tex_wavelet", 0, "density", 16.0, 21.0, {"method": "稀疏卷積"}),
    ("nodes/tex_domain_warp", 0, "passes", 3, 5, {}),
    ("pieces", 0, "count", 10000, 12000, {"amount": 50.0, "move": [6.0, 0.0]}),
)
# (those that had a limit before)
OTHERS = (
    ("nodes/tex_ae_fractal", 0, "complexity", 20.0, 23.0, {}),
    ("nodes/tex_domain_warp", 0, "detail", 11.0, 13.0, {}),
    ("nodes/tex_fractal_noise", 0, "detail", 11.0, 13.0, {}),
    ("nodes/tex_loop_noise", 0, "detail", 11.0, 13.0, {}),
    ("nodes/tex_noise", 0, "detail", 15.0, 18.0, {}),
    ("nodes/tex_voronoi", 0, "detail", 15.0, 18.0, {}),
    ("nodes/tex_wavelet", 0, "detail", 11.0, 13.0, {}),
    ("nodes/tex_worley", 0, "detail", 8.0, 10.0, {}),
)


def engine():
    try:
        return fx.Engine()
    except fx.FilterError as exc:
        raise unittest.SkipTest(str(exc))


def draw(eng, name, output, settings):
    d = fx.get("builtin:" + name)
    assert d.error is None, d.error
    vals = {p.name: fx.uniform_value(p, settings.get(p.name), 0) for p in d.params}
    w, h = TALL if name == "pieces" else (W, H)
    y, x = np.mgrid[0:h, 0:w]
    pic = np.stack([x * 4, y * 6 % 256, (x + y) % 7 * 36, np.full_like(x, 255)], -1).astype(np.uint8)
    with eng.ctx:
        (ta, _), _, _ = eng._targets(w, h)
        ta.write(pic.tobytes())
        return np.frombuffer(eng.run_tex(d, vals, ta, w, h, output=output, src_on=not name.startswith("nodes/tex_")).read(), np.uint8).reshape(h, w, 4).copy()


class LayerLimits(unittest.TestCase):
    def test_a_little_more_than_the_most_is_the_most(self):
        eng = engine()
        for name, output, param, most, more, settings in CASES + OTHERS:
            with self.subTest(filter=name, param=param, output=output):
                a, b = (draw(eng, name, output, {**settings, param: v}) for v in (most, more))
                self.assertGreater(len(np.unique(a[..., :3])), 3)              # (something is drawn)
                self.assertTrue((a == b).all())

    def test_less_is_still_less(self):
        """The limit takes nothing away below it."""
        eng = engine()
        for name, output, param, most, _more, settings in CASES:
            with self.subTest(filter=name, param=param, output=output):
                a, b = (draw(eng, name, output, {**settings, param: v}) for v in (most, 5 if name == "pieces" else most - 1))
                self.assertFalse((a == b).all())

    def test_an_infinite_number(self):
        """Only where OpenGL is drawn by the processor (the test machines), in a process of its own that is ended when it does not come
        to an end: on a card that does not have the limit it would take the whole screen along."""
        if not on_the_processor(engine()):
            self.skipTest("a real graphics card")
        for name, output, param, *_ in CASES + OTHERS:
            with self.subTest(filter=name, param=param, output=output):
                r = subprocess.run([sys.executable, os.path.abspath(__file__), "infinite", name, str(output), param], cwd=ROOT, timeout=60,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual((r.returncode, r.stdout.strip()), (0, "same"), r.stderr[-800:])


def on_the_processor(eng):
    with eng.ctx:
        return any(n in eng.ctx.info["GL_RENDERER"].lower() for n in ("llvmpipe", "softpipe"))


def infinite(name, output, param):
    """Prints "same" when the largest numbers there are draw what the most does."""
    eng = fx.Engine()
    assert on_the_processor(eng)
    most, settings = next((c[3], c[5]) for c in CASES + OTHERS if (c[0], c[1], c[2]) == (name, output, param))
    want = draw(eng, name, output, {**settings, param: most})
    same = all((draw(eng, name, output, {**settings, param: v}) == want).all() for v in ((MOST,) if isinstance(most, int) else (1e9, math.inf)))
    print("same" if same else "other")


if __name__ == "__main__":
    if sys.argv[1:2] == ["infinite"]:
        infinite(sys.argv[2], int(sys.argv[3]), sys.argv[4])
    else:
        unittest.main()
