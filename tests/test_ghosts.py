"""殘影 and 軌跡 (ghosts.py): the clip drawn again at times before this one, faded, so a moving clip leaves copies (殘影)
or a streak (軌跡) behind it; a still clip is as it was; the CPU and the card draw the same."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, ghosts, project, render, renderexport  # noqa: E402
from test_edit import S  # noqa: E402

APP = QApplication.instance() or QApplication([])
MOVE = {"keys": [[0, -1.0, 0, 0, 0, 0], [S, 1.0, 0, 0, 0, 0]]}     # across the canvas in a second


def gl_renderer():
    try:
        from kiasecut import glrender
        return glrender.GLRenderer()
    except Exception:
        return None


class GhostTests(unittest.TestCase):
    def setUp(self):
        pic = os.path.join(tempfile.mkdtemp(), "red.png")
        im = QImage(64, 36, QImage.Format_RGB32)
        im.fill(QColor("#ff0000"))
        im.save(pic)
        self.p = project.new(1920, 1080, 30)
        self.c = {"id": "a", "type": "image", "name": "x", "start_us": 0, "duration_us": 2 * S, "source_start_us": 0,
                  "media": {"path": pic, "width": 64, "height": 36},
                  "transform": {"x": dict(MOVE), "y": 0.0, "scale": 0.1, "rotation": 0.0, "opacity": 1.0}}
        self.p["tracks"] = [{"id": "t", "kind": "video", "name": "v", "clips": [self.c]}]
        project.link(self.p)
        project.refresh_duration(self.p)

    def reds(self, frame, renderer=None):
        img = (renderer or render.Renderer(None)).render(self.p, frame, 480, 270)
        return [img.pixelColor(x, 135).red() for x in range(480)]

    def runs(self, reds, lit=20):
        """The stretches of lit px along the row: [(first x, last x)]."""
        out, start = [], None
        for x, r in enumerate(reds + [0]):
            if r > lit and start is None:
                start = x
            elif r <= lit and start is not None:
                out.append((start, x - 1))
                start = None
        return out

    def add(self, ref, **params):
        e = edit.add_effect(self.p, "a", ref)
        e["params"].update(params)
        return e

    def test_echo_leaves_copies_behind(self):
        self.assertEqual(len(self.runs(self.reds(15))), 1)
        self.add(ghosts.ECHO, delay=4.0, copies=3)
        self.assertEqual(project.visual_effects(self.c), [])      # (not run as a filter on the picture)
        self.assertTrue(renderexport.needs_renderer(self.p))
        reds = self.reds(15)
        runs = self.runs(reds)
        self.assertEqual(len(runs), 4)                            # the clip and 3 copies, each 4 frames (32 px) further left
        peaks = [max(reds[a:b + 1]) for a, b in runs]
        self.assertEqual(peaks[-1], max(peaks))                   # the clip itself in front, at full red
        self.assertLess(peaks[0], peaks[1])                       # the oldest the faintest

    def test_echo_hides_the_clip_itself(self):
        self.add(ghosts.ECHO, delay=4.0, copies=2, show_clip=False)
        runs = self.runs(self.reds(15))
        self.assertEqual(len(runs), 2)
        self.assertLess(runs[-1][1], 240 + 8)                     # (the clip is at 15 / 30 s: in the middle; nothing there)

    def test_trail_is_one_streak(self):
        sharp = self.runs(self.reds(15))[0]
        self.add(ghosts.TRAIL, length=0.2, samples=32)
        runs = self.runs(self.reds(15), lit=5)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][1], sharp[1])                    # ahead of the clip: nothing
        self.assertLess(runs[0][0], sharp[0] - 40)                # behind it a streak of 0.2 s (48 px)

    def test_trail_copies_stay_put_frame_to_frame(self):
        self.add(ghosts.TRAIL, length=0.5, samples=10)
        a = {u for u, *_ in ghosts.plan(self.c, 15 * S // 30, 30)["copies"]}
        b = {u for u, *_ in ghosts.plan(self.c, 16 * S // 30, 30)["copies"]}
        self.assertGreaterEqual(len(a & b), 8)

    def test_still_clip_leaves_nothing(self):
        self.c["transform"]["x"] = 0.0
        sharp = self.reds(30)
        self.add(ghosts.TRAIL)
        self.assertEqual(self.runs(self.reds(30)), self.runs(sharp))       # (the copies lie under it: its edges a little fuller)

    def test_not_before_the_clip(self):
        self.add(ghosts.ECHO)
        self.assertEqual(ghosts.plan(self.c, 0, 30)["copies"], [])
        self.add(ghosts.TRAIL)                                    # (the first that is on is the one)
        self.assertEqual(ghosts.effect_of(self.c)["filter"], ghosts.ECHO)

    def test_switched_off(self):
        sharp = self.reds(15)
        e = self.add(ghosts.ECHO)
        edit.set_effect_enabled(self.p, "a", e["id"], False)
        self.assertIsNone(ghosts.plan(self.c, S // 2, 30))
        self.assertEqual(self.reds(15), sharp)

    def test_tint(self):
        self.add(ghosts.ECHO, delay=4.0, copies=1, tint=[0.0, 0.0, 1.0, 1.0], amount=1.0, start=1.0)
        img = render.Renderer(None).render(self.p, 15, 480, 270)
        runs = self.runs([img.pixelColor(x, 135).blue() for x in range(480)])
        self.assertEqual(len(runs), 1)                            # the copy blue, the clip itself red
        self.assertLess(runs[0][1], self.runs(self.reds(15))[-1][0])

    def test_gpu_draws_it_too(self):
        gl = gl_renderer()
        if gl is None:
            self.skipTest("no OpenGL")
        for ref, params in ((ghosts.ECHO, {"delay": 4.0, "copies": 3, "amount": 0.5}),
                            (ghosts.TRAIL, {"length": 0.2, "end_scale": 0.5, "mode": "相加"})):
            self.c["effects"] = []
            self.add(ref, **params)
            cpu, gpu = self.reds(15), self.reds(15, gl)
            a, b = self.runs(cpu), self.runs(gpu)
            self.assertEqual(len(a), len(b), ref)
            self.assertLessEqual(max(abs(x - y) for p, q in zip(a, b) for x, y in zip(p, q)), 2, ref)
            self.assertLessEqual(sum(abs(x - y) > 12 for x, y in zip(cpu, gpu)), 2, ref)     # (8-bit sums: a little apart)


if __name__ == "__main__":
    unittest.main()
