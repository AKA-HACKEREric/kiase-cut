"""LUT: .cube files read (3D, 1D, domains, Resolve's older range line) and written; the LUT effect samples the file on the GPU as
lut.apply does on the CPU; the Log 轉換 effect gives what logcurves.py works out, each camera's grey card where its maker says."""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, logcurves, lut  # noqa: E402

APP = QApplication.instance() or QApplication([])


def ramp(h=24, w=64):
    """A picture with every sort of colour in it (RGBA uint8)."""
    yy, xx = np.mgrid[0:h, 0:w]
    pic = np.zeros((h, w, 4), np.uint8)
    pic[..., 0] = xx * 255 // (w - 1)
    pic[..., 1] = yy * 255 // (h - 1)
    pic[..., 2] = (xx * 7 + yy * 13) % 256
    pic[..., 3] = 255
    return pic


def warm(rgb):
    """A test look: warmer and with more contrast."""
    rgb = np.asarray(rgb, np.float64)
    out = np.clip((rgb - 0.5) * 1.2 + 0.5, 0, 1) ** np.array([0.9, 1.0, 1.15])
    return out


class Files(unittest.TestCase):
    def test_3d_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = lut.write_cube(os.path.join(d, "warm.cube"), warm(lut.grid(17)), 17, "Warm")
            t = lut.table(path)
            self.assertEqual((t.size, t.title, t.data.shape), (17, "Warm", (17, 17, 17, 3)))
            x = np.random.default_rng(2).random((200, 3))
            self.assertLess(np.abs(lut.apply(t, x) - warm(x)).max(), 0.02)        # (17 points a side: close, not exact)
            self.assertIs(lut.table(path), t)                                       # (kept while the file is unchanged)

    def test_1d_and_the_domain(self):
        text = "TITLE \"half\"\nLUT_1D_SIZE 3\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 2 2 2\n0 0 0\n0.25 0.25 0.25\n0.5 0.5 1.0\n"
        t = lut.parse_cube(text)
        got = lut.apply(t, np.array([[1.0, 1.0, 1.0], [2.0, 0.0, 2.0]]))
        self.assertTrue(np.allclose(got, [[0.25, 0.25, 0.25], [0.5, 0.0, 1.0]], atol=1e-4))
        t2 = lut.parse_cube("LUT_3D_INPUT_RANGE 0 2\nLUT_3D_SIZE 2\n" + "\n".join("0 0 0" for _ in range(8)))
        self.assertEqual((t2.lo, t2.hi), ((0.0,) * 3, (2.0,) * 3))

    def test_bad_files_say_why(self):
        for text in ("nothing here", "LUT_3D_SIZE 2\n0 0 0\n", "LUT_3D_SIZE 2\n" + "1 2\n" * 8):
            with self.assertRaises(lut.LutError):
                lut.parse_cube(text)
        with self.assertRaises(lut.LutError):
            lut.table("/no/such/file.cube")


class Curves(unittest.TestCase):
    def test_the_shoulder_keeps_grey_and_room_above(self):
        x = np.array([0.0, 0.09, 0.18, 0.18 * 8, 0.18 * 32])
        y = logcurves.tone(x, logcurves.TONES[1])
        self.assertTrue(np.allclose(y[:3], x[:3]))                                   # (grey and below as they were)
        self.assertLess(y[3], 0.8)                                                   # (3 stops over: not white yet)
        self.assertGreater(y[4], 0.85)
        self.assertTrue(np.all(np.diff(logcurves.tone(np.linspace(0, 20, 200), logcurves.TONES[1])) > 0))

    def test_gamut_compression(self):
        inside = np.array([[0.5, 0.4, 0.3], [0.18, 0.18, 0.18]])
        self.assertTrue(np.allclose(logcurves.compress_gamut(inside), inside))       # (well inside: as it was)
        out = logcurves.compress_gamut(np.array([[0.6, -0.1, 0.05]]))
        self.assertGreaterEqual(out.min(), -1e-9)                                    # (drawn in: no negative light)
        self.assertAlmostEqual(out[0, 0], 0.6)                                       # (the brightest channel stays)

    def test_grey_cards_where_the_makers_say(self):
        grey = {"slog3": 420 / 1023, "vlog": 0.4233, "logc3": 0.3910}
        for key, code in grey.items():
            self.assertAlmostEqual(float(logcurves.CURVES[key](np.array(code))), 0.18, delta=0.002, msg=key)

    def test_every_curve_rises(self):
        x = np.linspace(0.05, 0.95, 50)
        for key, f in logcurves.CURVES.items():
            y = f(x)
            self.assertTrue(np.all(np.diff(y) > 0), key)

    def test_matrices_keep_white(self):
        for _label, _c, gamut in logcurves.CAMERAS:
            self.assertTrue(np.allclose(logcurves.colour_matrix(gamut).sum(1), 1.0, atol=1e-6), gamut)


class OnTheGPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.eng = fx.Engine()
        except fx.FilterError:
            cls.eng = None

    def setUp(self):
        if self.eng is None:
            self.skipTest("no OpenGL for filters")

    def run_fx(self, ref, **set_):
        d = fx.get(ref)
        self.assertIsNone(d.error)
        vals = {q.name: fx.uniform_value(q, set_.get(q.name), 0) for q in d.params}
        return d, self.eng.run(d, vals, ramp())

    def test_the_lut_effect_is_lut_apply(self):
        with tempfile.TemporaryDirectory() as dd:
            path = lut.write_cube(os.path.join(dd, "warm.cube"), warm(lut.grid(33)), 33)
            _d, out = self.run_fx("builtin:lut", file=path)
            want = lut.apply(lut.table(path), ramp()[..., :3] / 255.0)
            self.assertLessEqual(np.abs(out[..., :3].astype(int) - np.round(want * 255)).max(), 2)
            _d, half = self.run_fx("builtin:lut", file=path, amount=0.0)
            self.assertLessEqual(np.abs(half.astype(int) - ramp()).max(), 1)
        _d, none = self.run_fx("builtin:lut", file="")                       # (no file: the colours as they came)
        self.assertLessEqual(np.abs(none.astype(int) - ramp()).max(), 1)
        _d, gone = self.run_fx("builtin:lut", file="/no/such.cube")
        self.assertLessEqual(np.abs(gone.astype(int) - ramp()).max(), 1)

    def test_log_convert_is_logcurves(self):
        for i, (label, _c, _g) in enumerate(logcurves.CAMERAS):
            with self.subTest(camera=label):
                _d, out = self.run_fx("builtin:log_convert", camera=label, exposure=0.5)
                want = logcurves.convert(ramp()[..., :3] / 255.0, i, 0.5, logcurves.TONES[1], logcurves.OUTS[0])
                self.assertLessEqual(np.abs(out[..., :3].astype(int) - np.round(want * 255)).max(), 2, label)


if __name__ == "__main__":
    unittest.main()


class Export(unittest.TestCase):
    def test_a_grade_as_a_cube(self):
        try:
            fx.Engine()
        except fx.FilterError:
            self.skipTest("no OpenGL for filters")
        from kiasecut import render
        with tempfile.TemporaryDirectory() as dd:
            src = lut.write_cube(os.path.join(dd, "warm.cube"), warm(lut.grid(33)), 33)
            effects = [fx.new_effect("builtin:lut", "e1"), fx.new_effect("builtin:lut", "e2"), fx.new_effect("builtin:blur", "e3")]
            effects[0]["params"]["file"] = src
            effects[1]["params"].update(file=src, amount=0.5)
            r = render.Renderer()
            rows, left = lut.grade_rows(r, effects, 0, 33)
            self.assertEqual(len(left), 1)                                           # (the blur: no colour grade)
            path = lut.write_cube(os.path.join(dd, "grade.cube"), rows, 33)
            t = lut.table(path)
            x = np.random.default_rng(3).random((300, 3))
            once = lut.apply(lut.table(src), x)
            want = once * 0.5 + lut.apply(lut.table(src), once) * 0.5
            self.assertLess(np.abs(lut.apply(t, x) - want).max(), 0.03)              # (8-bit steps and the grid: close)
            self.assertFalse(lut.pointwise(fx.new_effect("builtin:blur", "x")))
            self.assertTrue(lut.pointwise(fx.new_effect("builtin:color_adjust", "x")))
