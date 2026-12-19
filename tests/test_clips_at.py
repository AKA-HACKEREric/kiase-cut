"""A frame finds its clips by halving (render.clips_at): the same clips, in the same order, as looking at every clip
with on_frame - on tracks with gaps, overlaps of transitions, clips a frame long or shorter, other frame rates, and an
old file's track not in order (looked through instead). Then a frame of the renderer with a 相機 object put in after it
was drawn once: the camera found per view (_has_camera_clips) is found again."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import project, render  # noqa: E402

APP = QApplication.instance() or QApplication([])
US = 1_000_000


def track(rnd, n, overlap=True):
    clips, at, end = [], rnd.randrange(0, US), 0
    for i in range(n):
        dur = rnd.choice([rnd.randrange(1, US // 30), rnd.randrange(US // 30, 3 * US)])
        dur = max(dur, end - at + 1)                            # (none inside another: a transition's next one ends later)
        end = at + dur
        clips.append({"id": f"c{i}", "start_us": at, "duration_us": dur})
        step = dur + rnd.choice([0, 0, rnd.randrange(0, US)])
        if overlap and rnd.random() < 0.2 and dur > US // 2:
            step = dur - rnd.randrange(1, US // 4)              # (a transition: the next starts inside this one, ends after it)
        at += step
    return clips


class ClipsAt(unittest.TestCase):
    def test_same_as_looking_at_every_clip(self):
        rnd = random.Random(5)
        for fps in (24, 29.97, 30, 60):
            clips = track(rnd, 400)
            self.assertTrue(render.in_order(clips))
            end = clips[-1]["start_us"] + clips[-1]["duration_us"]
            for _ in range(600):
                t = rnd.choice([rnd.randrange(-US, end + US), rnd.choice(clips)["start_us"] + rnd.randrange(-2, 3)])
                self.assertEqual([c["id"] for c in render.clips_at(clips, t, fps)],
                                 [c["id"] for c in clips if render.on_frame(c, t, fps)], (fps, t))

    def test_a_track_out_of_order_is_looked_through(self):
        rnd = random.Random(6)
        clips = track(rnd, 300, overlap=False)
        clips[10], clips[200] = clips[200], clips[10]
        self.assertFalse(render.in_order(clips))
        for c in rnd.sample(clips, 50):
            t = c["start_us"] + c["duration_us"] // 2
            self.assertEqual(render.clips_at(clips, t, 30), [k for k in clips if render.on_frame(k, t, 30)])

    def test_a_list_changed_is_looked_at_again(self):
        rnd = random.Random(7)
        clips = track(rnd, 100, overlap=False)
        self.assertTrue(render.in_order(clips))
        clips.append({"id": "back", "start_us": 0, "duration_us": US})       # (longer, another last clip: not in order now)
        self.assertFalse(render.in_order(clips))
        self.assertIn("back", [c["id"] for c in render.clips_at(clips, US // 2, 30)])


class CameraFound(unittest.TestCase):
    def test_a_camera_object_added_to_the_view_drawn(self):
        from kiasecut import glrender
        p = project.new()
        clips = [{"id": f"t{i}", "type": "text", "start_us": i * US, "duration_us": US, "text": {"content": "x"},
                  "transform": {}} for i in range(60)]
        p["tracks"] = [{"id": "v", "kind": "video", "clips": clips}]
        project.refresh_duration(p)
        r = glrender.make(None)
        r.render(p, 5, 64, 36)
        self.assertIsNone(r.level_camera(p.get("camera"), p["tracks"], p["fps"], 5 * US))
        p["tracks"].append({"id": "c", "kind": "video", "clips": [{"id": "cam", "type": "image", "start_us": 100 * US,
                                                                    "duration_us": US, "camera": {"fov": 40.0},
                                                                    "transform": {}}]})
        r.render(p, 5, 64, 36)                                  # (the same view, changed: a 相機 object later on)
        self.assertEqual(r.level_camera(p.get("camera"), p["tracks"], p["fps"], 5 * US), {"on": True})


if __name__ == "__main__":
    unittest.main()
