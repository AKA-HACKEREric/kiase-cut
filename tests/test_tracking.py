"""動態追蹤 (tracking.py): matching, following points through a real video file, and the keys applying writes."""
import math
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import curves, edit, project, tracking  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
W, H, FPS, FRAMES = 320, 180, 30, 40


def path_of(i):
    """Where the moving patch's centre is in frame i (px): a curve, a few px a frame."""
    return 100 + 3.2 * i, 80 + 25 * math.sin(i / 8)


def make_video(folder):
    rng = np.random.default_rng(3)
    back = (rng.random((H, W)) * 60 + 40).astype(np.uint8)
    patch = (rng.random((24, 24)) * 255).astype(np.uint8)
    out = os.path.join(folder, "moving.mp4")
    proc = subprocess.Popen([find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", str(FPS),
                             "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-g", "10", out], stdin=subprocess.PIPE)
    for i in range(FRAMES):
        f = back.copy()
        x, y = path_of(i)
        x0, y0 = int(round(x)) - 12, int(round(y)) - 12
        f[y0:y0 + 24, x0:x0 + 24] = patch
        proc.stdin.write(f.tobytes())
    proc.stdin.close()
    proc.wait()
    return out


def level(clip, *more):
    p = project.new(1920, 1080, FPS)
    p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": [clip]},
                   {"id": "t2", "kind": "video", "name": "v2", "clips": list(more)}]
    return project.link(p)


def video_clip(path, cid="v", dur=FRAMES / FPS):
    return {"id": cid, "type": "video", "name": "x", "start_us": 0, "duration_us": int(dur * S), "source_start_us": 0,
            "media": {"path": path, "duration_us": int(dur * S), "width": W, "height": H}, "transform": {}}


class Matching(unittest.TestCase):
    def test_find_whole_and_shifted(self):
        rng = np.random.default_rng(1)
        big = rng.random((120, 120)) * 255
        pat = big[40:61, 50:71]                          # centre (60, 50)
        x, y, score = tracking.find(big, pat, 55, 47, 10)
        self.assertAlmostEqual(x, 60, delta=0.05)
        self.assertAlmostEqual(y, 50, delta=0.05)
        self.assertGreater(score, 0.99)

    def test_flat_pattern_scores_nothing(self):
        s = np.full((30, 30), 7.0)
        self.assertEqual(float(tracking.ncc(s, np.full((5, 5), 7.0)).max()), 0.0)


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class Following(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = make_video(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self, at_frame):
        c = video_clip(self.path)
        x, y = path_of(at_frame)
        tk = tracking.new_track(1)
        tk["size"], tk["search"] = 30 / W, 60 / W
        tracking.put_points(tk, round(at_frame * S / FPS), [[x / W, y / H]])
        return c, tk

    def check(self, samples, frames):
        self.assertEqual(len(samples), len(frames))
        for (t, pts), i in zip(samples, frames):
            self.assertEqual(t, round(i * S / FPS))
            x, y = path_of(i)
            self.assertAlmostEqual(pts[0][0] * W, x, delta=0.75, msg=f"frame {i}")
            self.assertAlmostEqual(pts[0][1] * H, y, delta=0.75, msg=f"frame {i}")

    def test_forwards(self):
        c, tk = self.start(0)
        seen = []
        samples, why = tracking.track(c, tk, 0, (FRAMES - 1) * S / FPS, FPS, progress=lambda t, p: seen.append(t))
        self.assertEqual(why, "end")
        self.check(samples, range(0, FRAMES))
        self.assertEqual(len(seen), FRAMES - 1)

    def test_backwards(self):
        c, tk = self.start(FRAMES - 1)
        samples, why = tracking.track(c, tk, (FRAMES - 1) * S / FPS, 0, FPS)
        self.assertEqual(why, "end")
        self.check(samples, range(FRAMES - 1, -1, -1))

    def test_cancel_keeps_what_was_found(self):
        c, tk = self.start(0)
        n = []
        samples, why = tracking.track(c, tk, 0, S, FPS, progress=lambda t, p: n.append(t), cancelled=lambda: len(n) >= 5)
        self.assertEqual((why, len(samples)), ("cancelled", 6))

    def test_not_a_video(self):
        c, tk = self.start(0)
        c["type"] = "image"
        with self.assertRaises(tracking.TrackError):
            tracking.track(c, tk, 0, S, FPS)


class Data(unittest.TestCase):
    def test_merge_and_points_at(self):
        tk = tracking.new_track(2)
        tracking.merge_samples(tk, [(100, [[0.1, 0.2, 0.9], [0.3, 0.4, 0.95]]), (50, [[0, 0, 1], [1, 1, 1]])])
        tracking.merge_samples(tk, [(100, [[0.5, 0.5, 1], [0.6, 0.6, 1]])])
        self.assertEqual([s[0] for s in tk["samples"]], [50, 100])
        self.assertEqual(tracking.points_at(tk, 100), [[0.5, 0.5], [0.6, 0.6]])
        self.assertEqual(tracking.points_at(tk, 70), tracking.default_points(2))
        tracking.put_points(tk, 100, [[0.2, 0.2], [0.8, 0.8]])
        self.assertEqual(tracking.points_at(tk, 100), [[0.2, 0.2], [0.8, 0.8]])


def tracked(n, rows):
    """A 1920x1080 video clip filling the canvas whose track has samples rows [(t_us, [(u, v)])]."""
    c = video_clip("x.mp4", "v", 2)
    c["media"].update(width=1920, height=1080)
    tk = tracking.new_track(n)
    tracking.merge_samples(tk, [(t, [(u, v, 1.0) for u, v in pts]) for t, pts in rows])
    c["track"] = tk
    return c


def target(cid="g", start=0, dur=2, kind="image"):
    return {"id": cid, "type": kind, "name": "g", "start_us": start, "duration_us": int(dur * S), "source_start_us": 0,
            "media": {"path": "g.png", "duration_us": int(dur * S), "width": 1920, "height": 1080}, "transform": {}}


class Applying(unittest.TestCase):
    def test_position_follows_the_point(self):
        c = tracked(1, [(0, [(0.5, 0.5)]), (S // 2, [(0.75, 0.25)]), (S, [(0.5, 0.75)])])
        g = target()
        g["transform"] = {"x": 0.1, "y": 0.0}
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "position", 0, 1920, 1080)
        tf = g["transform"]
        self.assertAlmostEqual(curves.value(tf["x"], 0), 0.1)
        self.assertAlmostEqual(curves.value(tf["x"], S // 2), 0.6, places=4)       # a quarter of the width = half a half-canvas
        self.assertAlmostEqual(curves.value(tf["y"], S // 2), 0.5, places=4)       # (y up)
        self.assertAlmostEqual(curves.value(tf["y"], S), -0.5, places=4)
        self.assertEqual(len(tf["x"]["keys"]), 3)

    def test_reference_frame_keeps_the_target_there(self):
        c = tracked(1, [(0, [(0.5, 0.5)]), (S, [(0.6, 0.5)])])
        g = target()
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "position", S, 1920, 1080)
        self.assertAlmostEqual(curves.value(g["transform"]["x"], S), 0.0, places=5)
        self.assertAlmostEqual(curves.value(g["transform"]["x"], 0), -0.2, places=4)

    def test_times_shift_by_where_the_clips_start(self):
        c = tracked(1, [(0, [(0.5, 0.5)]), (S, [(0.6, 0.5)])])
        g = target(start=S // 2)
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "position", 0, 1920, 1080)
        self.assertAlmostEqual(g["transform"]["x"], 0.2, places=4)     # (one frame inside the target: a value, not a key)

    def test_rotation_and_scale_from_two_points(self):
        c = tracked(2, [(0, [(0.4, 0.5), (0.6, 0.5)]), (S, [(0.5, 0.4), (0.5, 0.8)])])
        g = target()
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "transform", 0, 1920, 1080)
        tf = g["transform"]
        # the line went from 384 px across to 432 px down: turned 90° (clockwise on screen) and 1.125 times as long
        self.assertAlmostEqual(curves.value(tf["rotation"], S), 90.0, places=3)
        self.assertAlmostEqual(curves.value(tf["scale"], S), 432 / 384, places=4)
        self.assertAlmostEqual(curves.value(tf["y"], S), -0.2, places=4)           # middle 0.5 -> 0.6 down

    def test_rotation_does_not_jump_round(self):
        rows = [(i * S // 10, [(0.5, 0.5), (0.5 + 0.1 * math.cos(math.radians(a)), 0.5 + 0.1 * math.sin(math.radians(a)))])
                for i, a in enumerate(range(150, 250, 10))]
        c = tracked(2, rows)
        g = target()
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "transform", 0, 1920, 1080)
        vals = [k[1] for k in g["transform"]["rotation"]["keys"]]
        self.assertTrue(all(b - a > 0 for a, b in zip(vals, vals[1:])), vals)

    def test_two_points_needed_for_transform(self):
        lv = level(tracked(1, [(0, [(0.5, 0.5)])]), target())
        with self.assertRaises(tracking.TrackError):
            tracking.apply(lv, "v", "g", "transform", 0, 1920, 1080)

    def test_shape_mask_moves(self):
        c = tracked(1, [(0, [(0.5, 0.5)]), (S, [(0.75, 0.5)])])
        g = target()
        g["mask"] = {"kind": "ellipse", "cx": 0.0, "cy": 0.0, "w": 0.2, "h": 0.2}
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "mask", 0, 1920, 1080)
        self.assertAlmostEqual(curves.value(g["mask"]["cx"], S), 0.5, places=4)

    def test_path_mask_moves(self):
        c = tracked(1, [(0, [(0.5, 0.5)]), (S, [(0.5, 0.75)])])
        g = target()
        g["mask"] = {"kind": "path", "paths": [{"nodes": [[0.4, 0.4, 0, 0, 0, 0], [0.6, 0.4, 0, 0, 0, 0], [0.5, 0.6, 0, 0, 0, 0]],
                                                 "closed": True}]}
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "mask", 0, 1920, 1080)
        moved = curves.value(g["mask"]["paths"], S)
        self.assertAlmostEqual(moved[0]["nodes"][0][1], 0.65, places=5)
        self.assertAlmostEqual(moved[0]["nodes"][0][0], 0.4, places=5)

    def test_four_corners_onto_a_new_perspective(self):
        quad = [(0.2, 0.2), (0.8, 0.25), (0.75, 0.8), (0.25, 0.7)]
        c = tracked(4, [(0, quad), (S, [(u + 0.1, v) for u, v in quad])])
        g = target()
        lv = level(c, g)
        tracking.apply(lv, "v", "g", "corners", 0, 1920, 1080)
        (e,) = g["effects"]
        self.assertEqual(e["filter"], tracking.CORNER_PIN)
        p = e["params"]
        ul = curves.value(p["p_ul"], 0)
        self.assertAlmostEqual(ul[0], 0.2, places=4)
        self.assertAlmostEqual(ul[1], 0.8, places=4)                                # (Y up)
        self.assertAlmostEqual(curves.value(p["p_lr"], S)[0], 0.85, places=4)
        tracking.apply(lv, "v", "g", "corners", 0, 1920, 1080)
        self.assertEqual(len(g["effects"]), 1)                                       # (the same one again)

    def test_no_overlap(self):
        lv = level(tracked(1, [(0, [(0.5, 0.5)])]), target(start=5 * S))
        with self.assertRaises(tracking.TrackError):
            tracking.apply(lv, "v", "g", "position", 0, 1920, 1080)

    def test_set_track_is_kept_as_data(self):
        lv = level(video_clip("x.mp4"), target())
        tk = tracking.new_track(4)
        tracking.set_track(lv, "v", tk)
        tk["n"] = 1
        self.assertEqual(edit.find(lv, "v")[1]["track"]["n"], 4)
        with self.assertRaises(edit.EditError):
            tracking.set_track(lv, "g", tk)
        tracking.set_track(lv, "v", None)
        self.assertNotIn("track", edit.find(lv, "v")[1])


if __name__ == "__main__":
    unittest.main()


class RackValues(unittest.TestCase):
    """動態追蹤 as global parameters (rack.py): offset, position, rotation, scale anywhere a rack value goes."""

    def setUp(self):
        from kiasecut import rack  # noqa: F401
        self.c = tracked(2, [(0, [(0.4, 0.5), (0.6, 0.5)]), (S, [(0.5, 0.4), (0.5, 0.8)])])
        self.c["start_us"] = S                          # (starts 1 s into the timeline)
        self.p = level(self.c, target())

    def values(self, t):
        from kiasecut import rack
        return rack.values(self.p, t).typed

    def test_made_and_followed(self):
        names = tracking.make_rack_params(self.p, "v")
        self.assertEqual(names, ["track1_offset", "track1_pos", "track1_rot", "track1_scale"])
        at0, at1, half = self.values(S), self.values(2 * S), self.values(S + S // 2)
        self.assertEqual(at0["track1_offset"][1], [0.0, 0.0])                        # (the centre frame: the first tracked)
        self.assertEqual(at0["track1_pos"][1], [0.0, 0.0])                           # (the middle of the canvas)
        self.assertEqual(at1["track1_offset"][1], [0.0, -108.0])                     # middle 0.5 -> 0.6 down: y up is -108 px
        self.assertAlmostEqual(at1["track1_rot"][1], 90.0, places=3)
        self.assertAlmostEqual(at1["track1_scale"][1], 432 / 384, places=4)
        self.assertEqual(half["track1_pos"][1], [0.0, -54.0])                        # (between two samples: along the line)
        self.assertEqual(self.values(0)["track1_offset"][1], [0.0, 0.0])            # (before the clip: held)
        self.assertEqual(tracking.make_rack_params(self.p, "v")[0], "track2_offset")

    def test_centre_frame_moved(self):
        tracking.make_rack_params(self.p, "v")
        from kiasecut import rack
        rid = rack.by_name(self.p, "track1_offset")["id"]
        tracking.set_rack_ref(self.p, rid, S)
        self.assertEqual(self.values(2 * S)["track1_offset"][1], [0.0, 0.0])
        self.assertEqual(self.values(S)["track1_offset"][1], [0.0, 108.0])

    def test_an_expression_reads_it(self):
        from kiasecut import propexpr, rack  # noqa: F401
        tracking.make_rack_params(self.p, "v")
        vals = rack.values(self.p, 2 * S)
        self.assertEqual(vals["track1_offset"], [0.0, -108.0])

    def test_one_point_has_no_turn(self):
        c = tracked(1, [(0, [(0.5, 0.5)])])
        p = level(c, target())
        self.assertEqual(tracking.make_rack_params(p, "v"), ["track1_offset", "track1_pos"])

    def test_wrong_kind_and_gone_clip(self):
        from kiasecut import rack
        tracking.make_rack_params(self.p, "v")
        rid = rack.by_name(self.p, "track1_rot")["id"]
        with self.assertRaises(tracking.TrackError):
            tracking.set_rack_track(self.p, rid, {"clip": "v", "what": "offset"})
        self.p["tracks"][0]["clips"].clear()
        self.assertEqual(self.values(2 * S)["track1_rot"][1], 0.0)                 # (nothing to follow: its own value)
