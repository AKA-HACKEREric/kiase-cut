"""What a track does to the sound on it - 靜音, 推桿, 聲像, its effects, with their keyframes - goes along as its clips are put in a
group, taken out of it, moved in and moved out: the mix is the same, sample by sample."""
import copy
import json
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import test_soundgraph as sg  # noqa: E402
from kiasecut import edit, project  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def keys(*pairs):
    return {"keys": [[int(t * S), v, 0.0, 0.0, 0.0, 0.0] for t, v in pairs]}


class GroupSound(unittest.TestCase):
    setUpClass, tearDownClass = (classmethod(getattr(sg.Base, n).__func__) for n in ("setUpClass", "tearDownClass"))
    sound, mixer = sg.Base.sound, sg.Base.mixer

    def clip(self, cid, path, kind="audio", start=0.0):
        c = {"id": cid, "type": kind, "name": cid, "start_us": int(start * S), "duration_us": S, "source_start_us": 0,
             "media": {"path": path, "duration_us": S}, "volume": 1.0}
        if kind == "video":
            c["media"].update(width=1920, height=1080)
            c["transform"] = {"x": 0.0, "y": 0.0, "scale": 0.2, "rotation": 0.0, "opacity": 1.0}
        return c

    def scene(self, start=0.0, **tracks):
        """v1, v2 (videos: low, high), a1, a2 (sounds: low, high), each on a track of its own with what `tracks` gives it."""
        p = project.new(1920, 1080, 30.0)
        p["tracks"] = []
        for cid, kind, path in (("a1", "audio", self.low), ("a2", "audio", self.high), ("v1", "video", self.low), ("v2", "video", self.high)):
            p["tracks"].append({"id": "t" + cid, "kind": kind, "name": cid, "clips": [self.clip(cid, path, kind, start)],
                                **copy.deepcopy(tracks.get(cid, {}))})
        p["tracks"].sort(key=lambda t: t["kind"] == "audio")
        project.refresh_duration(p)
        return project.link(p)

    def heard(self, p, seconds=1.6):
        view = project.link(json.loads(project.dumps(p)))                # (as it is stored and read)
        return self.sound(view, seconds)

    def same(self, a, b, msg):
        self.assertLess(float(np.abs(a - b).max()), 2e-3, msg)

    def round_trip(self, p, ids, msg=None):
        was = self.heard(p)
        g = edit.make_group(p, p, ids)
        self.same(self.heard(p), was, f"grouped {msg}")
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, f"ungrouped {msg}")
        return was

    def test_muted(self):
        for off in (("a1",), ("a2",), ("v1",), ("v2",), ("a1", "v2"), ("v1", "v2")):
            with self.subTest(off):
                self.round_trip(self.scene(**{k: {"muted": True} for k in off}), ["a1", "a2", "v1", "v2"], off)

    def test_the_fader_counts_once(self):
        for on in ({"a1": 0.5}, {"v2": 0.5}, {"v1": 0.4, "v2": 0.5, "a2": 0.3}):
            for ids in (["a1", "a2", "v1", "v2"], ["v2"], ["a1", "v2"], ["v1", "v2"]):
                with self.subTest((on, ids)):
                    self.round_trip(self.scene(**{k: {"gain": v} for k, v in on.items()}), ids, (on, ids))

    def test_pan_and_effects(self):
        low = sg.fx("eq", "e1")
        self.round_trip(self.scene(a1={"pan": -0.7}, v2={"pan": 0.5}), ["a1", "a2", "v1", "v2"], "pan")
        comp = self.scene(a1={"sound_effects": [low]}, v2={"sound_effects": [sg.fx("eq", "e2")], "gain": 0.6})
        self.round_trip(comp, ["a1", "a2", "v1", "v2"], "effects")

    def test_keyframes_stay_where_they_are_in_time(self):
        p = self.scene(start=0.4, a1={"gain": keys((0.5, 0.0), (1.2, 1.0))}, a2={"muted": keys((0.0, False), (0.9, True))},
                       v2={"pan": keys((0.4, -1.0), (1.4, 1.0))})
        self.round_trip(p, ["a1", "a2", "v1", "v2"])

    def test_nested(self):
        p = self.scene(start=0.2, a1={"muted": True}, v2={"gain": keys((0.2, 0.2), (1.0, 1.0))})
        was = self.heard(p)
        inner = edit.make_group(p, p, ["a1", "v2"])
        outer = edit.make_group(p, p, [inner["id"], "v1", "a2"])
        self.same(self.heard(p), was, "two deep")
        edit.ungroup_many(p, p, [outer["id"], inner["id"]])
        self.same(self.heard(p), was, "out again")

    def test_the_groups_own_track_was_turned_down_meanwhile(self):
        p = self.scene(a1={"gain": 0.5})
        g = edit.make_group(p, p, ["a1", "v2"])
        edit.find(p, g["id"])[0].update(gain=0.5, pan=0.3)
        was = self.heard(p)
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, "both faders")

    def test_moved_in_and_out(self):
        for on in ({"a2": {"muted": True}}, {"a2": {"gain": 0.4}}, {"a1": {"gain": 0.4}}, {"a1": {"muted": True}, "a2": {"muted": True}},
                   {"a2": {"gain": keys((0.3, 0.1), (1.2, 1.0))}}):
            with self.subTest(on):
                p = self.scene(start=0.3, **on)
                c = edit.find(p, "a1")[1]
                c["start_us"], c["duration_us"] = 0, int(0.3 * S)        # (there is room for a2 after it on its track)
                g = edit.make_group(p, p, ["a1", "v1"])
                was = self.heard(p)
                edit.move_into_group(p, p, ["a2"], g["id"])
                self.same(self.heard(p), was, "in")
                edit.move_out_of_group(p, p, ["a2"])
                self.same(self.heard(p), was, "out")

    def test_moved_between_two_that_share_a_fader(self):
        p = self.scene()
        inner = edit.make_group(p, p, ["a1", "v1"])
        outer = edit.make_group(p, p, [inner["id"], "a2"])
        edit.find(p, outer["id"])[0]["gain"] = 0.5
        was = self.heard(p)
        edit.move_into_group(p, p, ["a2"], inner["id"])
        self.same(self.heard(p), was, "the outer one counts once")

    # -- 獨奏, buses, and the tracks it leaves ------------------------------------------------------------------------------
    BUS = [{"id": "b1", "name": "B", "gain": 0.25}]
    TO_BUS = [{"to": "b1"}]

    def bused(self, **tracks):
        p = self.scene(**tracks)
        p["buses"] = copy.deepcopy(self.BUS)
        return project.link(p)

    def there_and_back(self, p, ids, msg, grouped=True, rounds=2):
        """Grouped and ungrouped `rounds` times: as it was heard each time (grouped: in the group too), and the very tracks it had,
        with what they had and what is on them."""
        was, tracks = self.heard(p), copy.deepcopy([dict(t, clips=[c["id"] for c in t["clips"]]) for t in p["tracks"]])
        self.assertGreater(sg.rms(was), 0.005, msg)
        for n in range(rounds):
            g = edit.make_group(p, p, ids)
            if grouped:
                self.same(self.heard(p), was, f"grouped {msg} {n}")
            edit.ungroup(p, p, g["id"])
            self.same(self.heard(p), was, f"ungrouped {msg} {n}")
            self.assertEqual([dict(t, clips=[c["id"] for c in t["clips"]]) for t in p["tracks"]], tracks, f"{msg} {n}")

    def test_a_soloed_track_with_its_fader_turned_down(self):
        for gain in (1.0, 0.5):
            self.there_and_back(self.scene(v2={"solo": True, "gain": gain}), ["a1", "v2"], gain)

    def test_a_track_into_a_bus(self):
        for gain in (1.0, 0.9):
            on = {"routes": self.TO_BUS, "gain": gain}
            self.there_and_back(self.bused(v2=on, a1={"routes": self.TO_BUS}), ["a1", "v2"], gain)
            self.there_and_back(self.bused(v2=on), ["a1", "v2"], gain, grouped=False)          # (one group, one way out: the topmost's)
            p = self.bused(v2=on)
            g = edit.make_group(p, p, ["a1", "v2"])
            self.assertEqual(edit.find(p, g["id"])[0]["routes"], self.TO_BUS)                  # (the fader moved or not)

    def test_each_setting_on_each_track_alone_and_together(self):
        low = [sg.fx("gain", "e1", gain=-6.0)]
        ways = {"solo": {"solo": True}, "bus": {"routes": self.TO_BUS}, "old bus": {"output": "b1"}, "muted": {"muted": True},
                "gain": {"gain": 0.5}, "pan": {"pan": -0.6}, "effects": {"sound_effects": low}}
        for ids in (["a1", "v2"], ["v1", "v2"], ["a1", "a2"], ["a1", "a2", "v1", "v2"]):
            for name, on in ways.items():
                for cid in (ids[0], ids[-1]):
                    with self.subTest((name, cid, ids)):
                        self.there_and_back(self.bused(**{cid: on}), ids, (name, cid, ids), grouped="bus" not in name, rounds=1)
        every = {"solo": True, "routes": self.TO_BUS, "gain": 0.5, "pan": -0.6, "sound_effects": low}
        for on in ({"v2": every, "a1": dict(every, gain=0.7, pan=0.6, sound_effects=[sg.fx("gain", "e2", gain=-3.0)])}, {"v2": every},
                   {"v1": {"gain": 0.4, "routes": self.TO_BUS}, "v2": {"gain": 0.5, "routes": self.TO_BUS, "pan": 0.4},
                    "a1": {"muted": True, "routes": self.TO_BUS}, "a2": {"solo": True, "routes": self.TO_BUS}}):
            with self.subTest(on):
                self.there_and_back(self.bused(**on), ["a1", "a2", "v1", "v2"], on)

    def test_no_empty_tracks_are_left(self):
        for on in ({}, {"v2": {"gain": 0.5}}, {"v1": {"gain": 0.5}}, {"v2": {"muted": True}}):
            for ids in (["a1", "v2"], ["v1", "v2"], ["a1", "a2"], ["a1", "a2", "v1", "v2"]):
                with self.subTest((on, ids)):
                    self.there_and_back(self.scene(**on), ids, (on, ids), rounds=3)

    def test_with_more_on_the_track(self):
        """v2 has another clip later on: its fader stays that one's."""
        p = self.scene(v2={"gain": 0.5, "solo": True})
        p["tracks"][1]["clips"].append(self.clip("late", self.high, "video", 1.1))
        project.refresh_duration(p)
        self.there_and_back(project.link(p), ["a1", "v2"], "late", rounds=3)

    def test_a_layer_grouped_over_another_does_not_go_back_under_it(self):
        """v1 and v3 grouped are over v2: taken apart they still are, v1's own track is under it."""
        p = self.scene(v1={"gain": 0.5})
        p["tracks"].insert(2, {"id": "tv3", "kind": "video", "name": "v3", "clips": [self.clip("v3", self.low, "video")]})
        p = project.link(p)
        g = edit.make_group(p, p, ["v1", "v3"])
        was = self.heard(p)
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, "ungrouped")
        self.assertEqual([c["id"] for t in p["tracks"] for c in t["clips"] if c["type"] == "video"], ["v2", "v1", "v3"])

    def test_the_groups_track_changed_meanwhile(self):
        """What the user did to the group's own track counts: a clip does not go back to a track that sends it elsewhere."""
        p = self.bused(v2={"gain": 0.5})
        g = edit.make_group(p, p, ["a1", "v2"])
        edit.find(p, g["id"])[0]["routes"] = copy.deepcopy(self.TO_BUS)
        was = self.heard(p)
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, "into the bus")
        t = edit.find(p, "v2")[0]
        self.assertEqual((t["routes"], t["gain"]), (self.TO_BUS, 0.5))

    def test_the_tracks_they_were_on_are_gone(self):
        p = self.scene(v2={"gain": 0.5, "solo": True})
        g = edit.make_group(p, p, ["a1", "v2"])
        was = self.heard(p)
        p["tracks"][:] = [t for t in p["tracks"] if t["clips"]]
        self.same(self.heard(p), was, "without the empty ones")
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, "ungrouped")

    def test_a_clip_that_cannot_go_back_under_another_is_not_soloed(self):
        """v1 (not soloed) is grouped with v2's second clip: the first is over it on its way back, so it stays above, on a track of its own."""
        p = self.scene(v2={"solo": True, "pan": 0.5})
        p["tracks"][1]["clips"].append(self.clip("late", self.high, "video", 1.0))
        project.refresh_duration(p)
        p = project.link(p)
        was = self.heard(p)
        for n in range(3):
            g = edit.make_group(p, p, ["v1", "late"])
            self.same(self.heard(p), was, f"grouped {n}")
            edit.ungroup(p, p, g["id"])
            self.same(self.heard(p), was, f"ungrouped {n}")
            many = len(p["tracks"]) if n == 0 else many
            self.assertEqual(len(p["tracks"]), many)          # (no more each time)

    def test_a_track_of_its_own_put_to_use_stays(self):
        p = self.scene(v2={"gain": 0.5})
        g = edit.make_group(p, p, ["a1", "v2"])
        t = edit.find(p, g["id"])[0]
        t["clips"].append(self.clip("late", self.high, "video", 1.2))
        edit.ungroup(p, p, g["id"])
        self.assertTrue(any(x is t for x in p["tracks"]))

    def test_a_design_is_stored_as_it_was(self):
        """KiaseDesign's documents (pages) get none of it."""
        p = self.scene()
        p["pages"] = []
        g = edit.make_group(p, p, ["a1", "a2"])
        self.assertFalse(any("home" in t for t in g["tracks"]) or any("made_for" in t for t in p["tracks"]))

    def test_pictures_need_no_tracks_of_their_own(self):
        """A still picture makes no sound: its track's fader keeps nothing apart."""
        p = self.scene(v1={"gain": 0.5}, v2={"gain": 0.5})
        for k in ("v1", "v2"):
            c = edit.find(p, k)[1]
            c["type"] = "image"
        n = len(p["tracks"])
        g = edit.make_group(p, p, ["v1", "v2"])
        self.assertEqual(len(p["tracks"]), n)
        self.assertFalse(any("gain" in t for t in g["tracks"]))


if __name__ == "__main__":
    unittest.main()
