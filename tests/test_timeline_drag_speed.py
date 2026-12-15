"""A long timeline's drags (the selection box, a clip, the playhead): the panels follow a selection box once, as it is let go
(not on every move: the inspector, the curves and the preview were rebuilt each time), and the snap targets are gathered once a
drag, not on every move and every paint - with the same answers as walking all the clips each time."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import project  # noqa: E402
from kiasecut.ui import timeline as tlmod  # noqa: E402
from kiasecut.ui.timeline import SNAP_PX, Timeline, US  # noqa: E402

APP = QApplication.instance() or QApplication([])


def long_project(rows=3, per_row=120):
    p = project.new(1920, 1080, 30)
    rng = random.Random(7)
    p["tracks"] = []
    for r in range(rows):
        t, clips = 0, []
        for i in range(per_row):
            d = rng.randint(2, 6) * US // 4
            c = {"id": f"c{r}_{i}", "type": "text", "name": f"c{r}_{i}", "start_us": t, "duration_us": d, "source_start_us": 0,
                 "transform": {"x": 0.0, "y": 0.0}, "text": {"content": "x", "size": 30.0}}
            if i % 9 == 0:                               # (some with keyframes: they are snap targets too)
                c["transform"]["x"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [d // 2, 0.5, 0, 0, 0, 0]]}
            clips.append(c)
            t += d + rng.randint(2, 4) * US // 4
        p["tracks"].append({"id": f"t{r}", "kind": "video", "name": f"v{r}", "clips": clips})
    project.refresh_duration(p)
    return project.link(p)


class DragSpeedTests(unittest.TestCase):
    def setUp(self):
        self.tl = Timeline()
        self.tl.resize(1200, 400)
        self.p = long_project()
        self.tl.set_project(self.p)
        self.tl.px_per_s, self.tl.scroll_s = 60.0, 0.0
        self.told = []
        self.tl.clipSelected.connect(lambda c: self.told.append(c and c["id"]))

    def gap(self, row=0):
        cl = self.p["tracks"][row]["clips"]
        for a, b in zip(cl, cl[1:]):
            end = a["start_us"] + a["duration_us"]
            x = self.tl._x((end + b["start_us"]) / 2 / US)
            if b["start_us"] - end >= US // 4 and x > self.tl.header_w + 20:
                return QPoint(int(x), int(self.tl.tops[row] + self.tl.row_h(row) / 2))
        self.fail("no gap")

    def test_selection_box_tells_the_panels_once(self):
        a = self.gap()
        QTest.mousePress(self.tl, Qt.LeftButton, Qt.NoModifier, a)
        for i in range(1, 30):
            QTest.mouseMove(self.tl, QPoint(a.x() + i * 15, a.y() + i * 3))
        self.assertEqual(self.told, [], "nothing told while the box is still drawn")
        self.assertTrue(self.tl.selected_ids, "but the clips under it show as selected")
        live = set(self.tl.selected_ids)
        QTest.mouseRelease(self.tl, Qt.LeftButton, Qt.NoModifier, QPoint(a.x() + 29 * 15, a.y() + 29 * 3))
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.tl.selected_ids, live)

    def test_selection_box_that_selects_nothing_tells_nothing_new(self):
        a = self.gap()
        QTest.mousePress(self.tl, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(self.tl, QPoint(a.x() + 2, a.y() + 20))             # (inside the gap: no clip)
        QTest.mouseMove(self.tl, QPoint(a.x() + 3, a.y() + 22))
        QTest.mouseRelease(self.tl, Qt.LeftButton, Qt.NoModifier, QPoint(a.x() + 3, a.y() + 22))
        self.assertEqual(self.tl.selected_ids, set())
        self.assertLessEqual(len(self.told), 1)

    def brute(self, t, exclude, playhead=True):
        best, limit = t, SNAP_PX / self.tl.px_per_s * US
        grid = self.tl._grid_line(t)
        for k in self.tl._snap_targets(exclude, playhead) + ([grid] if grid is not None else []):
            if abs(k - t) < limit:
                best, limit = k, abs(k - t)
        return best

    def test_snap_is_what_walking_every_clip_gives(self):
        rng = random.Random(3)
        clip = self.p["tracks"][1]["clips"][10]
        for exclude in (None, clip, {c["id"] for c in self.p["tracks"][0]["clips"][:5]}):
            self.tl.drag = {"clip": None, "mode": "seek", "moved": False}       # (a drag: the targets are kept)
            for _ in range(300):
                t = rng.uniform(0, 80 * US)
                self.assertEqual(self.tl._snap(t, exclude), self.brute(t, exclude), (exclude, t))
                self.assertEqual(self.tl._snap(t, exclude, playhead=False), self.brute(t, exclude, False))
            self.tl.drag = None
            for _ in range(50):
                t = rng.uniform(0, 80 * US)
                self.assertEqual(self.tl._snap(t, exclude), self.brute(t, exclude))

    def test_targets_are_gathered_once_a_drag(self):
        calls = []
        real = tlmod.edit.key_times
        tlmod.edit.key_times = lambda c: calls.append(c["id"]) or real(c)
        try:
            self.tl.drag = {"clip": None, "mode": "seek", "moved": False}
            for i in range(20):
                self.tl._seek_to(self.tl.header_w + 100 + i * 7)
                self.tl._snap_guides()
            once = len(calls)
            self.assertLessEqual(once, 3 * 120)
            self.tl.px_per_s = 90.0                      # (a zoom: the beats that show change)
            self.tl._seek_to(self.tl.header_w + 300)
            self.assertGreater(len(calls), once)
        finally:
            tlmod.edit.key_times = real

    def test_guides_still_show_where_it_sits_on_a_target(self):
        c = self.p["tracks"][0]["clips"][4]
        self.tl.drag = {"clip": None, "mode": "seek", "moved": False}
        self.tl._seek_to(self.tl._x((c["start_us"] + c["duration_us"]) / US) + 1)
        self.assertEqual(self.tl._snap_guides(), [c["start_us"] + c["duration_us"]])


if __name__ == "__main__":
    unittest.main()
