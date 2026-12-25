"""A group that is shown more than once (Ctrl+D, Alt and dragged, cut in two): what is in it is the same clip, by the same id, in each of
them. Which one is meant: with keyframes and values the one the playhead is on (places.py), with 移入群組 the one it was picked in."""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QPoint, QPointF  # noqa: E402

import test_group_sound as gs  # noqa: E402
from kiasecut import edit, project  # noqa: E402
from kiasecut.places import Places  # noqa: E402
from kiasecut.ui import timeline as tl  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

S = gs.S
SCALE = [[0, 0.2, 0.0, 0.0, 0.0, 0.0], [900_000, 0.4, 0.0, 0.0, 0.0, 0.0]]


def scene(path="none.wav"):
    """v (0 - 1 s) in group G on track "low" (its fader at 0.5) and again at 2 s on "top" (at 0.8), that one moved to the right; w on a
    track of its own. (the project, the group, its copy)"""
    clip = lambda cid, start: gs.GroupSound.clip(None, cid, path, "video", start)      # noqa: E731
    p = project.new(1920, 1080, 30.0)
    p["tracks"] = [{"id": "low", "kind": "video", "name": "low", "clips": [clip("v", 0.0)]}, {"id": "top", "kind": "video", "name": "top", "clips": [], "gain": 0.8},
                   {"id": "own", "kind": "video", "name": "own", "clips": [clip("w", 5.0)]}]
    project.refresh_duration(p)
    project.link(p)
    g = edit.make_group(p, p, ["v"])
    edit.track_by_id(p, "low")["gain"] = 0.5
    k = edit.duplicate_clips(p, p, [g["id"]])[0]
    edit.find(p, k["id"])[0]["clips"].remove(k)
    k["start_us"], k["transform"]["x"] = 2 * S, 0.5
    edit.track_by_id(p, "top")["clips"].append(k)
    project.refresh_duration(p)
    return project.link(p), g, k


class Where(unittest.TestCase):
    def test_the_one_the_playhead_is_on(self):
        p, g, k = scene()
        where = Places(p)
        for t, want in ((0, 0), (0.5, 0), (0.99, 0), (1.5, 0), (2.0, 2), (2.5, 2), (9, 0)):      # (on none of them: the first)
            self.assertEqual(where.at("v", int(t * S), 30.0), want * S, t)
        self.assertEqual((where.at("w", 0, 30.0), where.at(k["id"], 0, 30.0), where.at("nothing", 0, 30.0)), (5 * S, 2 * S, None))

    def test_two_that_meet(self):
        """A frame is of the clip whose first frame it is, though its time may be a little before that one starts (24000/1001 pictures a second)."""
        p, g, k = scene()
        k["start_us"] = 1 * S
        fps = 24000 / 1001
        for frame in range(48):
            t = frame / fps * S
            self.assertEqual(Places(p).at("v", t, fps), 0 if frame < round(fps) else S, frame)

    def test_cut_in_two_the_half_that_shows_it(self):
        p, g, k = scene()
        edit.delete_many(p, [k["id"]])
        half = edit.split(p, g["id"], S // 2)
        half["start_us"] = 4 * S
        project.link(p)
        self.assertEqual([Places(p).at("v", int(t * S), 30.0) for t in (0.2, 0.7, 4.2)], [0, 0, 4 * S - S // 2])

    def test_in_a_group_in_a_group(self):
        p, g, k = scene()
        h = edit.make_group(p, p, [k["id"], "w"])                    # (2 - 6 s)
        again = edit.duplicate_clips(p, p, [h["id"]])[0]
        self.assertEqual([Places(project.link(p)).at("v", t * S, 30.0) // S for t in (0, 2, again["start_us"] // S)], [0, 2, again["start_us"] // S])

    def test_on_a_clip_of_the_group_that_is_not_on_yet(self):
        """The playhead is on the copy, not on the clip in it: still that copy's."""
        p, g, k = scene()
        edit.move_into_group(p, p, ["w"], k["id"])                    # (w: 3 s after v)
        self.assertEqual(Places(p).at("w", int(2.5 * S), 30.0), 5 * S)

    def test_as_abs_start_when_shown_once(self):
        p, g, k = scene()
        edit.delete_many(p, [k["id"]])
        self.assertEqual({c["id"]: Places(p).at(c["id"], 0, 30.0) for c in project.walk_clips(p["tracks"])}, edit.abs_starts(p))


class MovedFromTheOnePicked(unittest.TestCase):
    """edit.move_into_group's inside."""
    def moved(self, pick, nested=False):
        p, g, k = scene()
        h = edit.make_group(p, p, ["w"])
        around = []
        if nested:
            around = [edit.make_group(p, p, [c["id"]])["id"] for c in (g, k)]
        inside = {None: (), 0: (g["id"], *around[:1]), 1: (k["id"], *around[1:])}[pick]
        edit.move_into_group(p, p, ["v"], h["id"], inside=inside)
        t, c = edit.find(p, "v")
        return edit.abs_start(p, "v") / S, t.get("gain"), round(c["transform"]["x"], 3)

    def test_its_time_sound_and_place(self):
        for nested in (False, True):
            with self.subTest(nested):
                self.assertEqual(self.moved(0, nested), (0.0, 0.5, 0.0))
                self.assertEqual(self.moved(1, nested), (2.0, 0.8, 0.5))

    def test_not_said_it_is_the_first(self):
        self.assertEqual(self.moved(None), (0.0, 0.5, 0.0))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gs.GroupSound.setUpClass.__func__(cls)                       # (the sound files)
        cls.win = MainWindow()
        cls.win.resize(1500, 900)
        cls.win.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()
        gs.GroupSound.tearDownClass.__func__(cls)

    def open(self):
        p, g, k = scene(self.low)
        edit.find(p, "v")[1]["transform"]["scale"] = {"keys": copy.deepcopy(SCALE)}
        self.win.dirty = False
        self.win.set_project(p)
        self.win.apply("x", lambda lvl: None)
        return g["id"], k["id"]

    def at(self, seconds):
        """The playhead there."""
        self.win.pos = round(seconds * self.win.fps)

    def test_a_value_typed_is_kept_at_the_playhead_in_either(self):
        for t in (0.5, 2.5):
            with self.subTest(t):
                self.open()
                self.at(t)
                self.win.timeline.set_selection({"v"}, "v")
                self.win.on_param_edited(["v"], "transform", "scale", 0.9)
                keys = edit.find(self.win.container(), "v")[1]["transform"]["scale"]["keys"]
                self.assertEqual([(k[0], round(k[1], 3)) for k in keys], [(0, 0.2), (S // 2, 0.9), (900_000, 0.4)])

    def test_what_the_panels_are_given(self):
        self.open()
        c = edit.find(self.win.container(), "v")[1]
        self.win.timeline.set_selection({"v"}, "v")
        for t, start in ((0.5, 0), (2.5, 2 * S)):
            self.at(t)
            self.assertEqual((self.win.clip_time("v"), self.win.clip_times(["v"]), self.win.key_times(["v"]), self.win.placed(c)["start_us"]),
                             (S // 2, {"v": S // 2}, {"v": S // 2}, start))

    def test_to_the_next_keyframe_of_the_same_one(self):
        self.open()
        self.win.timeline.set_selection({"v"}, "v")
        for t, want in ((0.5, 0.9), (2.5, 2.9)):
            self.at(t)
            seen = []
            self.win.seek, was = seen.append, self.win.seek
            try:
                self.win.jump_key(1)
            finally:
                self.win.seek = was
            self.assertEqual(seen, [round(want * self.win.fps)])

    def test_into_a_group_from_the_lane_it_was_picked_on(self):
        for n, want in ((0, (0.0, 0.5)), (1, (2.0, 0.8))):
            with self.subTest(n):
                pair = self.open()
                win, line = self.win, self.win.timeline
                h = win.apply_root("g", lambda root: edit.make_group(root, root, ["w"]))["id"]
                line.open_groups = set(pair)
                line._layout()
                lane = next(ln for i in range(len(line.rows)) for ln in line.lanes(i) if ln["group"]["id"] == pair[n])
                pos = QPointF(line._x((lane["abs0"] + S // 2) / tl.US), lane["y"] + lane["h"] / 2)
                self.assertEqual(line._lane_hit(pos)[1]["id"], "v")
                got = []
                with mock.patch.object(tl, "Menu"), \
                        mock.patch.object(tl, "group_menu", lambda menu, level, skip, pick, span=None, when=None: got.append((pick, span))):
                    line._menu(pos.toPoint(), QPoint(0, 0))
                pick, span = got[0]
                self.assertEqual(span, (int(want[0] * S), int(want[0] * S) + S))      # (同時間: the groups at the time of that one)
                pick(h)
                level = win.container()
                self.assertEqual((edit.abs_start(level, "v") / S, edit.find(level, "v")[0].get("gain")), want)


if __name__ == "__main__":
    unittest.main()
