"""時間線用 GPU 繪圖 (timeline_gl.py) and what it rests on: finding a track's clips in view by halving (span), the clips'
bars gathered as arrays (Timeline._gather), what a GL timeline repaints (update's dirty rect). The GPU itself is not
here (offscreen Qt has none): tools/timelinebench.py draws with it on a real display."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import project  # noqa: E402
from kiasecut.ui import timeline_gl  # noqa: E402
from kiasecut.ui.timeline import PlayheadLine, Timeline, span  # noqa: E402

APP = QApplication.instance() or QApplication([])
US = 1_000_000


def track(rnd, n, overlap=False):
    clips, at = [], rnd.randrange(0, US)
    for i in range(n):
        dur = rnd.randrange(US // 20, 3 * US)
        if overlap and clips and rnd.random() < 0.3:     # a transition's overlap: into the clip before, never past its start
            at -= rnd.randrange(0, min(dur, clips[-1]["duration_us"]) // 2)
        clips.append({"id": f"c{i}", "type": "video", "start_us": at, "duration_us": dur})
        at += dur + (rnd.randrange(0, US) if rnd.random() < 0.3 else 0)
    return clips


class SpanTests(unittest.TestCase):
    def test_span_finds_exactly_the_clips_reaching_into_the_range(self):
        rnd = random.Random(4)
        for n in (0, 1, 2, 7, 300):
            for overlap in (False, True):
                clips = track(rnd, n, overlap)
                end = clips[-1]["start_us"] + clips[-1]["duration_us"] if clips else US
                arr = timeline_gl.TrackArrays(clips, lambda c: "#445566", lambda c: 0)
                for _ in range(60):
                    lo = rnd.randrange(-US, end + US)
                    hi = lo + rnd.choice([0, 1, US // 3, 5 * US, 100 * US])
                    want = [k for k, c in enumerate(clips)
                            if c["start_us"] <= hi and c["start_us"] + c["duration_us"] >= lo]
                    a, b = span(clips, lo, hi)
                    self.assertEqual(list(range(a, b)), want, (n, overlap, lo, hi))
                    self.assertEqual(list(range(*arr.span(lo, hi))), want, (n, overlap, lo, hi))

    def test_a_shifted_track_is_found_at_its_place(self):
        clips = track(random.Random(1), 20)
        c = clips[5]
        a, b = span(clips, 10 * US + c["start_us"] + 1, 10 * US + c["start_us"] + 1, at=10 * US)
        self.assertIn(5, range(a, b))


def proj(n=200):
    rnd = random.Random(7)
    p = project.new()
    p["tracks"] = [{"id": "v", "kind": "video", "name": "v", "clips": track(rnd, n)},
                   {"id": "a", "kind": "audio", "name": "a", "clips": [
                       dict(c, id="a" + c["id"], type="audio", media={"path": "x.wav", "duration_us": 600 * US})
                       for c in track(rnd, n)]}]
    project.refresh_duration(p)
    return p


class GatherTests(unittest.TestCase):
    def setUp(self):
        self.tl = Timeline()
        self.tl.resize(1000, 300)
        self.p = proj()
        self.tl.set_project(self.p)

    def gather(self, row, hidden=frozenset()):
        tl = self.tl
        bodies = timeline_gl.Bodies()
        lo, hi = tl._sec(tl.header_w) * US, tl._sec(tl.width()) * US
        shown = tl._gather(bodies, row, tl.rows[row], False, lo, hi, set(hidden))
        a, b = span(tl.rows[row]["clips"], lo, hi)
        return bodies.array(), shown, tl.rows[row]["clips"][a:b]

    def test_every_clip_in_view_gets_a_bar_and_the_wide_ones_are_painted_over(self):
        tl = self.tl
        tl.px_per_s, tl.scroll_s = 40.0, 5.0
        inst, shown, seen = self.gather(0)
        self.assertEqual(len(inst), len(seen))
        self.assertTrue(seen)
        x0 = tl.header_w + (seen[0]["start_us"] / US - tl.scroll_s) * tl.px_per_s
        self.assertAlmostEqual(inst[0, 0], max(x0, tl.header_w) + 0.5, places=3)
        wide = [c for c in seen if c["duration_us"] / US * tl.px_per_s - 1 > 24 + 1]
        self.assertTrue(set(map(id, wide)) <= set(map(id, shown)))
        if seen[0]["start_us"] / US < tl.scroll_s:          # (its left goes on out of view)
            self.assertTrue(int(inst[0, 12]) & timeline_gl.CUT_L)

    def test_zoomed_out_clips_are_slivers_with_nothing_over_them(self):
        tl = self.tl
        tl.zoom_fit()
        tl.px_per_s = 0.5
        inst, shown, seen = self.gather(0)
        self.assertEqual(len(inst), len(seen))
        self.assertTrue(all(int(f) & timeline_gl.SLIVER for f in inst[:, 12]))
        self.assertEqual(shown, [])

    def test_selection_hidden_and_missing_clips(self):
        tl = self.tl
        tl.px_per_s, tl.scroll_s = 0.5, 0.0
        clips = tl.rows[0]["clips"]
        pick, gone, lost = clips[3], clips[4], clips[5]
        tl.selected_ids = {pick["id"]}
        tl._primary = pick["id"]
        tl.set_missing({lost["id"]}, set())
        inst, shown, seen = self.gather(0, hidden={gone["id"]})
        self.assertEqual(len(inst), len(seen) - 1)               # the one being dragged is drawn where it goes instead
        i = seen.index(pick)
        flags = int(inst[i, 12])
        self.assertTrue(flags & timeline_gl.SEL and not flags & timeline_gl.SLIVER)
        self.assertAlmostEqual(float(inst[i, 7]), 0x50 * 3 // 2 / 255, places=4)
        self.assertIn(pick, shown)                               # (its keyframes: over it, however narrow)
        j = seen.index(lost) - 1                                 # (one before it is hidden)
        self.assertAlmostEqual(float(inst[j, 4]), 0xe0 / 255, places=3)

    def test_sound_clips_wide_enough_for_a_waveform_are_painted_over(self):
        tl = self.tl
        tl.scroll_s = 0.0
        durs = sorted(c["duration_us"] for c in tl.rows[1]["clips"])
        tl.px_per_s = 15 / (durs[len(durs) // 2] / US)              # the middle one 15 px wide
        _inst, shown, seen = self.gather(1)
        narrow = [c for c in seen if 6 <= c["duration_us"] / US * tl.px_per_s - 1 <= 24]
        self.assertTrue(narrow)
        self.assertTrue(set(map(id, narrow)) <= set(map(id, shown)))

    def test_arrays_are_made_again_when_the_clips_change(self):
        tl = self.tl
        t = tl.rows[0]
        arr = tl._track_arrays(t)
        self.assertIs(tl._track_arrays(t), arr)
        t["clips"].append({"id": "new", "type": "video", "start_us": 10 ** 9, "duration_us": US})
        self.assertIsNot(tl._track_arrays(t), arr)
        arr = tl._track_arrays(t)
        t["clips"][0]["color"] = "#ff0000"                       # (in place: only content_changed tells)
        tl.content_changed()
        self.assertIsNot(tl._track_arrays(t), arr)
        self.assertTrue(tl._track_arrays(t).has_own[0])
        arr = tl._track_arrays(t)
        tl.set_project(self.p, keep_view=True)
        self.assertIsNot(tl._track_arrays(t), arr)


class DirtyTests(unittest.TestCase):
    def test_a_gl_timeline_keeps_what_update_asked_for(self):
        tl = Timeline()
        tl.resize(800, 300)
        tl.gl = True                                             # (what update() does on a GL timeline: no GL needed)
        tl._dirty = None
        tl.update(10, 0, 9, 300)
        self.assertEqual(tl._dirty, QRect(10, 0, 9, 300))
        tl.update(QRect(200, 0, 9, 300))
        self.assertEqual(tl._dirty, QRect(10, 0, 199, 300))
        tl.update()
        self.assertIs(tl._dirty, True)
        tl.update(5, 5, 5, 5)
        self.assertIs(tl._dirty, True)                           # (all stays all)

    def test_the_playheads_line_moving_does_not_paint_the_timeline(self):
        """Its widget lies over the timeline, so Qt asks the timeline for a paint each time it moves, with nothing to draw."""
        tl = Timeline()
        tl.resize(800, 300)
        tl.gl, tl._head = True, PlayheadLine(tl)
        tl.set_project(proj(), keep_view=True)
        whole, here = tl.rect(), "this framebuffer"
        self.assertEqual(tl._to_paint(here), whole)              # (the first: an empty framebuffer)
        tl._drawn_on = here
        tl.scroll_s, tl.px_per_s = 0.0, 50.0
        tl.set_position(30, follow=False, playing=True)
        self.assertTrue(tl._to_paint(here).isEmpty())
        self.assertEqual(tl._to_paint(here), whole)              # (Qt's own wish, the line where it was: all of it)
        tl.set_position(31, follow=False, playing=True)
        tl.update(10, 0, 9, 300)
        self.assertEqual(tl._to_paint(here), QRect(10, 0, 9, 300))       # (something else was asked for too)
        tl.set_position(32, follow=False, playing=True)
        self.assertEqual(tl._to_paint("another"), whole)
        tl.set_position(33, follow=False, playing=True)
        tl.setFont(QFont("Arial", 17))                           # (Qt's own update() is not Timeline.update)
        self.assertEqual(tl._to_paint(here), whole)
        tl._head.setParent(None)
        tl._head = None


if __name__ == "__main__":
    unittest.main()
