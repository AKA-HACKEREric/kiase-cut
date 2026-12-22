"""A clip with a 曲線變速 that is cut or trimmed plays its part of the curve (project.curve_window): what is seen at every
moment of the timeline stays the same frame of its source, and what was trimmed off comes back when it is drawn out again."""
import copy
import json
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import audiomix, edit, project, transitions  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
CURVES = {
    "ramp": ([[0, 1], [0.5, 4], [1, 1]], False),
    "slow middle": ([[0, 3], [0.2, 3], [0.45, 0.2], [0.7, 0.2], [1, 5]], False),
    "back and forth": ([[0, 1], [0.3, 1], [0.5, -0.7], [0.7, 1], [1, 1]], True),
    "backwards": ([[0, -1], [1, -1]], True),
    "holds": ([[0, 2], [0.4, 0], [0.6, 0], [1, 2]], True),
}


def made(curve, dur=4 * S, src=5 * S, length=20 * S, start=3 * S):
    pts, rev = CURVES[curve]
    c = {"id": "v", "type": "video", "name": "x", "start_us": start, "duration_us": dur, "source_start_us": src,
         "media": {"path": "x.mp4", "duration_us": length, "width": 64, "height": 36},
         "transform": {"x": {"keys": [[0, 0.0, 0, 0, 0, 0], [S, 1.0, 0, 0, 0, 0]]}}, "volume": 1.0}
    p = project.new(64, 36, 30)
    p["tracks"][:] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
    project.link(p)
    edit.set_speed_curve(p, "v", pts, reverse=rev)
    return p, c


def seen(p, times):
    out = []
    for t in times:
        c = next((k for k in p["tracks"][0]["clips"] if k["start_us"] <= t < edit.end(k)), None)
        out.append(None if c is None else project.source_time(c, t - c["start_us"]))
    return out


class CutTests(unittest.TestCase):
    def same(self, before, after, msg="", tol=1000):
        pairs = [(a, b) for a, b in zip(before, after) if b is not None]
        self.assertTrue(pairs, msg)
        self.assertLess(max(abs(a - b) for a, b in pairs), tol, msg)       # (under a millisecond of the source)

    def test_split_keeps_every_frame(self):
        for name in CURVES:
            for part in (0.1, 0.37, 0.5, 0.9):
                p, c = made(name)
                times = np.linspace(c["start_us"], edit.end(c) - 1, 200)
                want, last = seen(p, times), edit.end(c)
                right = edit.split(p, "v", c["start_us"] + int(c["duration_us"] * part))
                got = seen(p, times)
                self.assertNotIn(None, got)
                self.same(want, got, f"{name} {part}")
                self.assertEqual(edit.end(right), last)
                self.assertEqual(edit.end(c), right["start_us"])
                self.assertEqual(right["transform"]["x"]["keys"][0][0], c["start_us"] - right["start_us"])

    def test_split_again_and_again(self):
        p, c = made("slow middle")
        times = np.linspace(c["start_us"], edit.end(c) - 1, 300)
        want = seen(p, times)
        for _ in range(4):
            for k in list(p["tracks"][0]["clips"]):
                edit.split(p, k["id"], k["start_us"] + k["duration_us"] // 3)
        self.assertEqual(len(p["tracks"][0]["clips"]), 16)
        self.same(want, seen(p, times))

    def test_trims_keep_every_frame_and_come_back(self):
        for name in CURVES:
            p, c = made(name)
            was = copy.deepcopy(project.unlinked(c))
            times = np.linspace(c["start_us"], edit.end(c) - 1, 200)
            want = seen(p, times)
            s, e = c["start_us"], edit.end(c)
            edit.trim_start(p, "v", s + int(0.3 * (e - s)))
            self.same(want, seen(p, times), name)
            edit.trim_end(p, "v", e - int(0.25 * (e - s)))
            self.same(want, seen(p, times), name)
            self.assertIn("window", c["speed_curve"])
            edit.trim_end(p, "v", e)
            edit.trim_start(p, "v", s)
            self.same(want, seen(p, times), name)
            self.assertEqual(c["speed_curve"], was["speed_curve"], name)           # (its whole curve again)
            self.assertEqual((c["start_us"], c["duration_us"]), (was["start_us"], was["duration_us"]))
            self.assertAlmostEqual(c["source_start_us"], was["source_start_us"], delta=3)
            self.assertAlmostEqual(c["speed"], was["speed"], places=5)

    def test_drawn_out_past_its_curve_goes_on_at_the_end_speed(self):
        p, c = made("ramp")
        times = np.linspace(c["start_us"], edit.end(c) - 1, 100)
        want, e = seen(p, times), edit.end(c)
        last = project.source_time(c, c["duration_us"])
        edit.trim_end(p, "v", e + 2 * S)
        self.assertEqual(edit.end(c), e + 2 * S)
        self.same(want, seen(p, times), tol=3000)
        self.assertAlmostEqual(project.source_time(c, c["duration_us"]) - last, 2 * S, delta=3000)      # (1x there)

    def test_never_past_the_source(self):
        for name in CURVES:
            p, c = made(name, src=int(0.3 * S), length=5 * S)
            e = edit.end(c)
            edit.trim_start(p, "v", 0)
            edit.trim_end(p, "v", 100 * S)
            lo, hi = project.source_window(c)
            self.assertGreaterEqual(lo, 0, name)
            self.assertLessEqual(hi, 5 * S + 50, name)
            if name in ("ramp", "slow middle"):                              # (forwards: it reached both ends of it)
                self.assertLess(lo, 1000, name)
                self.assertGreater(hi, 5 * S - 5000, name)
                self.assertGreater(edit.end(c), e)

    def test_trimmed_and_back_inside_the_curve_reaches_the_source_exactly(self):
        p, c = made("slow middle", src=0)
        s, e = c["start_us"], edit.end(c)
        edit.trim_start(p, "v", s + S)
        edit.trim_start(p, "v", 0)
        self.assertAlmostEqual(c["start_us"], s, delta=5)
        self.assertEqual(edit.end(c), e)

    def test_editing_a_cut_clip_edits_the_part_it_plays(self):
        p, c = made("ramp")
        right = edit.split(p, "v", c["start_us"] + c["duration_us"] // 2)
        shown = project.curve_shown(right)
        self.assertEqual([u for u, _s in shown], [0.0, 1.0])
        self.assertAlmostEqual(shown[0][1], 4.0, places=2)
        span = right["duration_us"] * project.speed(right)
        edit.set_speed_curve(p, right["id"], [[0, 4], [0.5, 2], [1, 1]])
        self.assertNotIn("window", right["speed_curve"])
        self.assertAlmostEqual(right["duration_us"] * project.speed(right), span, delta=3000)         # (the same part of its source)

    def test_plain_clips_are_cut_as_before(self):
        p, c = made("ramp")
        edit.set_speed(p, "v", 2.0)
        right = edit.split(p, "v", c["start_us"] + S)
        self.assertNotIn("speed_curve", right)
        self.assertEqual(right["source_start_us"], c["source_start_us"] + 2 * S)

    def test_backwards_stretches_are_found_in_a_cut_clip(self):
        p, c = made("back and forth")
        (lo, hi), = project.reverse_ranges(c)
        at = next(t for t in range(0, c["duration_us"], 1000) if project.plays_backwards(c, t))
        right = edit.split(p, "v", c["start_us"] + at + 200_000)
        (a, b), = project.reverse_ranges(c)
        (a2, b2), = project.reverse_ranges(right)
        self.assertAlmostEqual(b, hi, delta=S / 100)
        self.assertAlmostEqual(a2, lo, delta=S / 100)
        self.assertAlmostEqual(a, b2, delta=S / 100)                         # (the turn's frames are shared out at the cut)

    def test_sound_of_the_halves_is_the_sound_of_the_whole(self):
        p, c = made("ramp")
        ts = np.linspace(0, c["duration_us"] - 1, 500)
        whole = project.curve_source_offsets(c, ts) + c["source_start_us"]
        cut = c["duration_us"] // 3
        right = edit.split(p, "v", c["start_us"] + cut)
        a = project.curve_source_offsets(c, ts[ts < cut]) + c["source_start_us"]
        b = project.curve_source_offsets(right, ts[ts >= cut] - cut) + right["source_start_us"]
        self.assertLess(np.abs(np.concatenate([a, b]) - whole).max(), 1000)
        _path, src, long, _stream = audiomix.key_of(right)[:4]                # (all it plays is decoded)
        self.assertLessEqual(src, b.min() + 1)
        self.assertGreaterEqual(src + long, b.max() - 1)

    def test_laid_over_another_clip(self):
        """Shift + drag makes a transition: the clip gives up its head, or its tail, and what is left stays."""
        for head in (True, False):
            p, c = made("ramp")
            other = dict(copy.deepcopy(project.unlinked(c)), id="w")
            other.pop("speed_curve")
            other["speed"] = 1.0
            other["start_us"] = 0 if head else 20 * S
            other["duration_us"] = 3 * S
            p["tracks"][0]["clips"].append(other)
            dur = c["duration_us"]
            start = int(2.5 * S) if head else 20 * S - dur + S // 2
            ts = np.linspace(0, dur - 1, 100)
            want = [project.source_time(c, t) for t in ts]
            edit.overlap_move(p, "v", start)
            d = dur - c["duration_us"]
            self.assertGreater(d, 0)
            off = d if head else 0
            got = [project.source_time(c, t - off) if 0 <= t - off < c["duration_us"] else None for t in ts]
            self.same(want, got, f"head {head}")
            if head:                                                         # (and in the overlap it runs as if it were whole)
                k = transitions.earlier(c, d)
                self.same(want, [project.source_time(k, t) for t in ts])
            else:
                k = transitions.outgoing(c, edit.end(c) + d, 30, live=True)
                self.same(want, [project.source_time(k, t) for t in ts])


    def test_taken_out_of_a_compound(self):
        """展開複合片段: a clip with a curve that the compound's edges cut keeps its frames (and loses that much of its fades)."""
        p, c = made("slow middle", start=0)
        c["fade_out_us"] = 600_000
        comp = edit.make_compound(p, p, ["v"])
        dur, ts = c["duration_us"], np.linspace(0, c["duration_us"] - 1, 100)
        want = [project.source_time(c, t) for t in ts]
        cid = p["tracks"][0]["clips"][0]["id"]
        self.assertIsNotNone(comp)
        edit.trim_start(p, cid, 400_000)
        edit.trim_end(p, cid, dur - 300_000)
        edit.expand_compound(p, p, cid)
        k = next(x for t in p["tracks"] for x in t["clips"])
        self.assertEqual((k["start_us"], edit.end(k), k["fade_out_us"]), (400_000, dur - 300_000, 300_000))
        self.same(want, seen(p, ts))


class FileTests(unittest.TestCase):
    def test_only_a_cut_curve_needs_the_new_reader(self):
        p, c = made("ramp")
        data = project.stamp_version(json.loads(project.dumps(p)))
        self.assertLess(data["min_reader"], project.WINDOW_READER)
        edit.split(p, "v", c["start_us"] + c["duration_us"] // 2)
        data = project.stamp_version(json.loads(project.dumps(p)))
        self.assertEqual(data["min_reader"], project.WINDOW_READER)
        back = project.normalize(data) or data
        times = np.linspace(3 * S, 4 * S, 50)
        self.assertEqual(seen(p, times), [project.source_time(k, t - k["start_us"]) for t in times
                                         for k in back["compounds"][back["active_timeline"]]["tracks"][0]["clips"]
                                         if k["start_us"] <= t < edit.end(k)])


class ViewTests(unittest.TestCase):
    def test_editors_show_the_part(self):
        from kiasecut.ui.inspector import Inspector
        from kiasecut.ui.timeline import Timeline
        p, c = made("slow middle")
        right = edit.split(p, "v", c["start_us"] + c["duration_us"] // 3)
        ins = Inspector()
        ins.show_clips([right], 0, 30)
        field = ins.widgets["speed_curve"].field
        self.assertEqual(field.points, project.curve_shown(right))
        for u in (0.0, 0.2, 0.6, 1.0):
            self.assertAlmostEqual(field.speed_at(u), project.curve_speed(right, u * right["duration_us"]))
        field.grab()
        tl = Timeline()
        tl.resize(1200, 300)
        tl.set_project(p)
        tl.px_per_s, tl.scroll_s, tl.heights = 100.0, 0.0, {"t": 90}
        tl._layout()
        tl.toggle_speed_line(right)
        tl.grab()
        self.assertEqual(tl._speed_points(right), project.curve_shown(right))
        self.assertAlmostEqual(tl._source_room(c), 5 * S / 3, delta=2000)     # (3x at its start, 5 s of source before it)


if __name__ == "__main__":
    unittest.main()
