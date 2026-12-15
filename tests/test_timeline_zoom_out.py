"""A long project can be zoomed out until all of it is in view (a 3 hour film is 10800 px at 1 px/s, which showed a tenth of it
at most); a short one still stops at 1 px/s."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut.ui import timeline as tlmod  # noqa: E402
from kiasecut.ui.timeline import Timeline  # noqa: E402
from test_tracks import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def make(seconds):
    tl = Timeline()
    tl.resize(1300, 300)
    p = proj()
    p["duration_us"] = seconds * S
    tl.set_project(p)
    return tl


class ZoomOutTests(unittest.TestCase):
    def test_a_short_project_stops_at_one_pixel_a_second(self):
        tl = make(60)
        self.assertEqual(tl.min_zoom(), 1.0)
        tl.px_per_s = 5.0
        for _ in range(30):
            tl.zoom_time(0.5, 600)
        self.assertEqual(tl.px_per_s, 1.0)

    def test_a_long_one_zooms_out_until_all_of_it_is_in_view(self):
        tl = make(3 * 3600)
        avail = tl.width() - tl.header_w - 20
        self.assertLess(tl.min_zoom(), 0.2)
        self.assertGreaterEqual(tl.min_zoom() * 3 * 3600, avail * 0.9)       # (the whole of it fits, not much room to spare)
        tl.px_per_s = 5.0
        for _ in range(60):
            tl.zoom_time(0.5, 600)
        self.assertEqual(tl.px_per_s, tl.min_zoom())
        self.assertLessEqual(tl.px_per_s * 3 * 3600, avail * 1.2)

    def test_fit_shows_all_of_a_long_project(self):
        tl = make(3 * 3600)
        tl.zoom_fit()
        self.assertLessEqual(tl._x(3 * 3600), tl.width())
        self.assertEqual(tl.scroll_s, 0)
        short = make(10)
        short.zoom_fit()
        self.assertGreaterEqual(short.px_per_s, 2.0)                          # (as before)

    def test_it_paints_at_the_widest_zoom_and_labels_hours_whole(self):
        tl = make(3 * 3600)
        tl.px_per_s, tl.scroll_s = tl.min_zoom(), 0.0
        img = tl.grab()
        self.assertFalse(img.isNull())
        self.assertEqual(tlmod.clock_code(100 * 60 * S, 30).split(".")[0], "100:00")

    def test_a_saved_view_zoomed_out_comes_back(self):
        tl = make(3 * 3600)
        tl.set_view_state({"px_per_s": 0.1, "scroll_s": 0})
        self.assertEqual(tl.px_per_s, 0.1)


class ManyClipsTests(unittest.TestCase):
    """A track of hundreds of clips zoomed out: every clip is a few pixels, and drawing each must not walk the whole track."""

    def make(self, n=300):
        tl = Timeline()
        tl.resize(1300, 300)
        p = proj()
        clips = [{"id": f"k{i}", "type": "audio", "name": f"k{i}", "start_us": i * 4 * S, "duration_us": 3 * S, "source_start_us": 0,
                  "media": {"path": "x.wav", "duration_us": 3 * S}, "volume": 1.0, "transform": {}} for i in range(n)]
        p["tracks"] = [{"id": "a", "kind": "audio", "name": "a", "clips": clips}]
        p["duration_us"] = n * 4 * S
        tl.set_project(p)
        return tl

    def test_no_open_group_means_no_extra_lanes_and_no_walk(self):
        tl = self.make()
        self.assertEqual(tl.extra_lanes(tl.rows[0]), 0)
        calls = []
        real = tl.is_open
        tl.is_open = lambda c: calls.append(1) or real(c)
        tl.row_h(0)
        self.assertEqual(calls, [])

    def test_slivers_paint_and_a_selected_one_still_gets_its_outline(self):
        tl = self.make()
        tl.px_per_s, tl.scroll_s = tl.min_zoom(), 0.0
        plain = tl.grab().toImage()
        tl.set_selection({"k3"}, "k3")
        sel = tl.grab().toImage()
        self.assertNotEqual(plain, sel)

    def test_a_clip_with_its_row_given_is_the_same_as_one_found(self):
        tl = self.make(5)
        tl.px_per_s = 60.0
        before = tl.grab().toImage()
        real = tl._draw_clip
        seen = []
        tl._draw_clip = lambda *a, **k: (seen.append(k.get("row")), real(*a, **k))[1]
        tl.update()
        tl.grab()
        self.assertTrue(seen and all(r == 0 for r in seen))
        self.assertEqual(tl.grab().toImage(), before)


if __name__ == "__main__":
    unittest.main()
