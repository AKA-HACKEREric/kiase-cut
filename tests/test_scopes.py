"""調色示波器: scopes.py's numbers and the 示波器 panel drawing them."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import scopes  # noqa: E402
from kiasecut.ui import scopes_panel  # noqa: E402

APP = QApplication.instance() or QApplication([])


def picture(h, w, rgb):
    a = np.zeros((h, w, 4), np.uint8)
    a[..., :3] = rgb
    a[..., 3] = 255
    return a


class Numbers(unittest.TestCase):
    def test_luma_wave_puts_a_flat_grey_on_one_row(self):
        g = scopes.luma_wave(picture(20, 64, (128, 128, 128)), columns=32)
        self.assertEqual(g.shape, (256, 32))
        rows = np.nonzero(g.max(axis=1))[0]
        self.assertEqual(list(rows), [255 - 128])
        self.assertTrue(np.all(g[127] == 1.0))

    def test_left_black_right_white(self):
        a = picture(10, 40, (0, 0, 0))
        a[:, 20:, :3] = 255
        g = scopes.luma_wave(a, columns=4)
        self.assertGreater(g[255, 0], 0)        # bottom row (black) on the left
        self.assertEqual(g[0, 0], 0)
        self.assertGreater(g[0, 3], 0)          # top row (white) on the right
        self.assertEqual(g[255, 3], 0)

    def test_parade_splits_channels(self):
        r, g, b = scopes.parade(picture(8, 8, (255, 0, 64)), columns=8)
        self.assertGreater(r[0].max(), 0)       # red at the top
        self.assertGreater(g[255].max(), 0)     # green at the bottom
        self.assertGreater(b[255 - 64].max(), 0)

    def test_vectorscope_grey_is_in_the_middle(self):
        glow, colour = scopes.vectorscope(picture(10, 10, (90, 90, 90)), size=64)
        ys, xs = np.nonzero(glow)
        self.assertEqual((set(ys.tolist()), set(xs.tolist())), ({32}, {32}))

    def test_vectorscope_red_lands_on_the_red_target(self):
        glow, colour = scopes.vectorscope(picture(10, 10, (191, 0, 0)), size=256)
        ys, xs = np.nonzero(glow)
        _, cb, cr = dict((n, (n, cb, cr)) for n, cb, cr in scopes.target_points())["R"]
        self.assertAlmostEqual(xs[0], (cb + 0.5) * 256, delta=1.5)
        self.assertAlmostEqual(ys[0], (0.5 - cr) * 256, delta=1.5)
        self.assertGreater(colour[ys[0], xs[0], 0], colour[ys[0], xs[0], 1])     # drawn red

    def test_targets_and_skin_line_inside_the_rim(self):
        for _n, cb, cr in scopes.target_points():
            self.assertLess(cb * cb + cr * cr, 0.25)
        cb, cr = scopes.skin_line()
        self.assertLess(cb, 0)                   # (skin: red-yellow, up and to the left)
        self.assertGreater(cr, 0)

    def test_histogram(self):
        a = picture(10, 10, (10, 20, 30))
        a[:5, :, :3] = 200
        h = scopes.histogram(a)
        self.assertEqual(set(h), {"y", "r", "g", "b"})
        self.assertEqual(h["r"][10], 1.0)
        self.assertEqual(h["r"][200], 1.0)
        self.assertEqual(h["g"][11], 0.0)


class Panel(unittest.TestCase):
    def test_reads_the_source_and_paints_every_kind(self):
        img = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(200, 60, 30))
        p = scopes_panel.ScopesPanel()
        p.source = lambda: img
        p.resize(400, 300)
        p.show()
        for kind, _t in scopes_panel.KINDS:
            p.tabs._choose(kind)
            p.settle()
            self.assertIsNotNone(p.view.data, kind)
            self.assertTrue(p.view.pictures, kind)
            p.view.grab()                         # (paints without failing)
        arr = scopes_panel.to_array(img)
        self.assertEqual(arr.shape[1], scopes.READ_W)
        self.assertEqual(tuple(arr[0, 0]), (200, 60, 30, 255))

    def test_hidden_panel_reads_nothing(self):
        calls = []
        p = scopes_panel.ScopesPanel()
        p.source = lambda: calls.append(1)
        p.frame_shown()
        p.refresh()
        self.assertEqual(calls, [])
        self.assertTrue(p.stale)

    def test_histogram_picture(self):
        h = scopes.histogram(picture(4, 4, (255, 0, 0)))
        img = scopes_panel.histogram_image(h)
        self.assertEqual((img.width(), img.height()), (scopes_panel.HIST_W, scopes_panel.HIST_H))
        right = img.pixelColor(scopes_panel.HIST_W - 1, scopes_panel.HIST_H // 2)    # (red at 255: a full column at the right edge)
        self.assertGreater(right.red(), right.green())

    def test_only_the_newest_picture_is_shown(self):
        p = scopes_panel.ScopesPanel()
        p.resize(300, 200)
        p.show()
        shown = []
        p.view.set_data = lambda kind, data, pics=None: shown.append(kind)
        img = QImage(64, 36, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(10, 200, 30))
        p.source = lambda: img
        p.refresh()
        p.tabs._choose("vector")             # (a job of the luma waveform may still be on its way: it is not shown)
        p.settle()
        self.assertEqual(shown[-1], "vector")
        self.assertNotIn("luma", shown)

    def test_no_picture(self):
        p = scopes_panel.ScopesPanel()
        p.show()
        p.refresh()
        self.assertIsNone(p.view.data)
        p.view.grab()


if __name__ == "__main__":
    unittest.main()
