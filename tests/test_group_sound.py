"""What a track does to the sound on it - 靜音, 推桿, 聲像, its effects, with their keyframes - goes along as its clips are put in a
group, taken out of it, moved in and moved out: the mix is the same, sample by sample. It is moved, not copied: a track left empty has
none of it any more. 獨奏 and the buses are the level's: never in a group, 獨奏 on the group's own track (all of it is heard then)."""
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

    def bused(self, start=0.0, **tracks):
        p = self.scene(start, **tracks)
        p["buses"] = copy.deepcopy(self.BUS)
        return project.link(p)

    def listed(self, p):
        """The tracks with what they do, and the ids of what is on them."""
        return copy.deepcopy([dict(t, clips=[c["id"] for c in t["clips"]]) for t in p["tracks"]])

    def soloed(self, p, ids):
        """Project p with 獨奏 on each track that has a sound of ids: what is left of it once one of them had it and they were grouped."""
        q = project.link(json.loads(project.dumps(p)))
        for t in q["tracks"]:
            if any(c["id"] in ids for c in t["clips"]):
                t["solo"] = True
        return q

    def clean(self, p):
        """No track in a group has 獨奏 or a bus."""
        def walk(tracks, inside):
            for t in tracks:
                if inside:
                    self.assertFalse({"solo", "routes", "output", "sends"} & set(t), t)
                for c in t["clips"]:
                    if project.is_group(c):
                        walk(c["tracks"], True)
        walk(p["tracks"], False)

    def there_and_back(self, p, ids, msg, grouped=True, rounds=2):
        """Grouped and ungrouped `rounds` times: as it was heard each time (grouped: in the group too), and the very tracks it had,
        with what they had and what is on them. When only some of them are soloed, the others are from then on too."""
        on = [bool(t.get("solo")) for t in p["tracks"] if any(c["id"] in ids for c in t["clips"])]
        if any(on):
            self.assertGreater(sg.rms(self.heard(p)), 0.005, msg)
        q = self.soloed(p, ids) if any(on) else p
        was, tracks = self.heard(q), self.listed(q)
        self.assertGreater(sg.rms(was), 0.005, msg)
        for n in range(rounds):
            g = edit.make_group(p, p, ids)
            self.clean(p)
            if grouped:
                self.same(self.heard(p), was, f"grouped {msg} {n}")
            edit.ungroup(p, p, g["id"])
            self.same(self.heard(p), was, f"ungrouped {msg} {n}")
            self.assertEqual(self.listed(p), tracks, f"{msg} {n}")

    def test_a_soloed_track_with_its_fader_turned_down(self):
        """The group's track is soloed, so all of the group is heard; ungrouped, both of them are."""
        for gain, alone, both in ((1.0, 0.1768, 0.25), (0.5, 0.0884, 0.1976)):
            p = self.scene(v2={"solo": True, "gain": gain})
            self.assertAlmostEqual(sg.rms(self.heard(p)), alone, 3)
            self.there_and_back(p, ["a1", "v2"], gain)
            self.assertAlmostEqual(sg.rms(self.heard(p)), both, 3)
            self.assertEqual([bool(t.get("solo")) for t in p["tracks"]], [False, True, True, False])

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
                        p = self.bused(**{cid: on})
                        self.there_and_back(p, ids, (name, cid, ids), grouped="bus" not in name, rounds=1)
                        self.assertEqual([t["id"][1:] for t in p["tracks"] if t.get("solo")],
                                         sorted(ids, key=lambda k: (k[0] == "a", k)) if name == "solo" else [])
        every = {"solo": True, "routes": self.TO_BUS, "gain": 0.5, "pan": -0.6, "sound_effects": low}
        for on in ({"v2": every, "a1": dict(every, gain=0.7, pan=0.6, sound_effects=[sg.fx("gain", "e2", gain=-3.0)])}, {"v2": every},
                   {"v1": {"gain": 0.4, "routes": self.TO_BUS}, "v2": {"gain": 0.5, "routes": self.TO_BUS, "pan": 0.4},
                    "a1": {"muted": True, "routes": self.TO_BUS}, "a2": {"solo": True, "routes": self.TO_BUS}}):
            with self.subTest(on):                              # (only some soloed: all are then - in the group on one way out)
                one_way = len({json.dumps(on.get(k, {}).get("routes")) for k in ("a1", "a2", "v1", "v2")}) == 1
                self.there_and_back(self.bused(**on), ["a1", "a2", "v1", "v2"], on, grouped=one_way)

    def test_no_empty_tracks_are_left(self):
        for on in ({}, {"v2": {"gain": 0.5}}, {"v1": {"gain": 0.5}}, {"v2": {"muted": True}}):
            for ids in (["a1", "v2"], ["v1", "v2"], ["a1", "a2"], ["a1", "a2", "v1", "v2"]):
                with self.subTest((on, ids)):
                    self.there_and_back(self.scene(**on), ids, (on, ids), rounds=3)

    def test_with_more_on_the_track(self):
        """v2 has another clip later on: its fader and its 獨奏 stay that one's; the group has its own, and all of it is heard."""
        p = self.scene(v2={"gain": 0.5, "solo": True})
        p["tracks"][1]["clips"].append(self.clip("late", self.high, "video", 1.1))
        project.refresh_duration(p)
        p = project.link(p)
        self.there_and_back(p, ["a1", "v2"], "late", rounds=3)
        self.assertEqual([(t.get("gain", 1.0), bool(t.get("solo"))) for t in p["tracks"]], [(1.0, False), (0.5, True), (1.0, True), (1.0, False)])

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
        """The group is on v2's track: sent into a bus there, v2 stays in it; a1 goes back to its own track, and out as that one does."""
        p = self.bused(v2={"gain": 0.5})
        g = edit.make_group(p, p, ["a1", "v2"])
        edit.find(p, g["id"])[0]["routes"] = copy.deepcopy(self.TO_BUS)
        edit.ungroup(p, p, g["id"])
        t = edit.find(p, "v2")[0]
        self.assertEqual((t["routes"], t["gain"], len(p["tracks"])), (self.TO_BUS, 0.5, 4))
        self.assertNotIn("routes", edit.find(p, "a1")[0])
        self.same(self.heard(p), self.heard(self.bused(v2={"gain": 0.5, "routes": self.TO_BUS})), "each its own way")
        p = self.bused(v2={"gain": 0.9, "routes": self.TO_BUS})             # (and taken out of the bus it was in, it stays out)
        g = edit.make_group(p, p, ["a1", "v2"])
        edit.find(p, g["id"])[0].pop("routes")
        was = self.heard(p)
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, "out of the bus")

    def test_the_tracks_they_were_on_are_gone(self):
        p = self.scene(v2={"gain": 0.5, "solo": True})
        g = edit.make_group(p, p, ["a1", "v2"])
        was = self.heard(p)
        p["tracks"][:] = [t for t in p["tracks"] if t["clips"]]
        self.same(self.heard(p), was, "without the empty ones")
        edit.ungroup(p, p, g["id"])
        self.same(self.heard(p), was, "ungrouped")

    def test_a_clip_that_cannot_go_back_under_another_is_soloed_too(self):
        """v1 (not soloed) is grouped with v2's second clip: v2's first is over v1's own track, so v1 stays above, on a track of its own -
        soloed, as all of the group was."""
        p = self.scene(v2={"solo": True, "pan": 0.5})
        p["tracks"][1]["clips"].append(self.clip("late", self.high, "video", 1.0))
        project.refresh_duration(p)
        p = project.link(p)
        self.assertAlmostEqual(sg.rms(self.heard(p)), 0.1397, 3)
        was = self.heard(self.soloed(p, ["v1"]))
        self.assertAlmostEqual(sg.rms(was), 0.2253, 3)
        for n in range(3):
            g = edit.make_group(p, p, ["v1", "late"])
            self.clean(p)
            self.same(self.heard(p), was, f"grouped {n}")
            edit.ungroup(p, p, g["id"])
            self.same(self.heard(p), was, f"ungrouped {n}")
            self.assertTrue(edit.find(p, "v1")[0].get("solo"))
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

    # -- in one place at a time -----------------------------------------------------------------------------------------------
    EVERY = {"muted": False, "gain": 0.5, "pan": -0.6}

    def each(self, p):
        """{clip id: the mix with the other clips' own volume at 0}."""
        out = {}
        for c in project.walk_clips(p["tracks"]):
            if c["type"] in ("audio", "video"):
                q = json.loads(project.dumps(p))
                for k in (k for comp in q["compounds"].values() for t in comp["tracks"] for k in t["clips"] if "volume" in k):
                    k["volume"] = 1.0 if k["id"] == c["id"] else 0.0
                out[c["id"]] = self.sound(project.link(q), 2.2)
        return out

    def each_same(self, a, b, msg):
        self.assertEqual(set(a), set(b), msg)
        for k in a:
            self.same(a[k], b[k], f"{msg}: {k}")

    def late(self, p, tid, cid="late"):
        """One more clip on track tid, after the one that is there."""
        t = edit.track_by_id(p, tid)
        t["clips"].append(self.clip(cid, self.high if t["kind"] == "audio" else self.low, t["kind"], 1.1))
        project.refresh_duration(p)
        return project.link(p)

    def plain(self, t):
        self.assertFalse(edit._channel(t) or t.get("solo"), t)

    def full(self, eid):
        return dict(self.EVERY, sound_effects=[sg.fx("gain", eid, gain=-6.0)])

    def test_a_track_left_empty_has_nothing_any_more(self):
        p = self.scene(v2=dict(self.full("e1"), solo=True), a1=dict(self.full("e2"), solo=True))
        g = edit.make_group(p, p, ["a1", "v2"])
        self.assertIs(edit.find(p, g["id"])[0], edit.track_by_id(p, "tv2"))               # (no track of its own)
        self.assertEqual(len(p["tracks"]), 4)
        self.plain(edit.track_by_id(p, "ta1"))
        self.assertEqual((edit._channel(edit.track_by_id(p, "tv2")), edit.track_by_id(p, "tv2")["solo"]), ({}, True))
        self.clean(p)
        edit.track_by_id(p, "tv2").pop("solo")                                       # (獨奏 is off where it is seen: all is heard)
        self.assertGreater(min(sg.rms(x, 0.2, 0.8) for x in self.each(p).values()), 0.01)

    def test_no_clip_goes_through_a_setting_twice_or_misses_it(self):
        """The tracks have more clips on them, not in the group: those keep the settings, the group has its own."""
        for more in (("tv2",), ("ta1",), ("tv2", "ta1"), ()):
            for ids in (["a1", "v2"], ["v1", "v2"], ["v2"], ["a1", "a2", "v2"]):
                with self.subTest((more, ids)):
                    p = self.scene(v2=self.full("e1"), a1=dict(self.full("e2"), gain=0.7, pan=0.4), v1={"gain": 0.8})
                    for tid in more:
                        p = self.late(p, tid, "late" + tid)
                    was, tracks = self.each(p), self.listed(p)
                    g = edit.make_group(p, p, ids)
                    self.each_same(self.each(p), was, "grouped")
                    edit.ungroup(p, p, g["id"])
                    self.each_same(self.each(p), was, "ungrouped")
                    self.assertEqual(self.listed(p), tracks)

    def test_a_track_others_send_into_keeps_its_settings(self):
        """a2 goes through v2's (or a1's) track: that one's fader and 獨奏 are a2's too, whatever is on it."""
        for into, on in (("v2", {}), ("a1", {}), ("v2", {"solo": True})):
            with self.subTest((into, on)):
                p = self.scene(a2={"gain": 0.8, "routes": [{"to": "t" + into}]}, **{into: dict(self.full("e1"), **on)})
                was, tracks = self.each(self.soloed(p, ["a1", "v2"]) if on else p), self.listed(p)
                for _ in range(2):
                    g = edit.make_group(p, p, ["a1", "v2"])
                    self.clean(p)
                    self.each_same(self.each(p), was, "grouped")
                    edit.ungroup(p, p, g["id"])
                    self.each_same(self.each(p), was, "ungrouped")
                self.assertEqual([edit._channel(t) for t in p["tracks"]], [edit._channel(t) for t in tracks])
                g = edit.make_group(p, p, ["a1", "v2"])
                edit.delete_many(p, [g["id"]])
                self.same(self.each(p)["a2"], was["a2"], "deleted")

    def test_moved_in_and_out_its_settings_go_along(self):
        for more in (False, True):
            for on in (self.full("e1"), {"muted": True}, {"gain": keys((0.0, 0.1), (0.9, 1.0))}):
                with self.subTest((more, on)):
                    p = self.scene(a2=on, v1={"gain": 0.8})
                    p = self.late(p, "ta2") if more else p
                    was = self.each(p)
                    g = edit.make_group(p, p, ["a1", "v1"])
                    edit.move_into_group(p, p, ["a2"], g["id"])
                    self.each_same(self.each(p), was, "in")
                    if not more:
                        self.plain(edit.track_by_id(p, "ta2"))
                    n = len(p["tracks"])
                    edit.move_out_of_group(p, p, ["a2"])
                    self.each_same(self.each(p), was, "out")
                    self.assertEqual((edit.find(p, "a2")[0]["id"], len(p["tracks"])), ("ta2", n))
                    self.each_same(self.each(self.regrouped(p, g)), was, "ungrouped")

    def regrouped(self, p, g):
        edit.ungroup(p, p, g["id"])
        return p

    def test_a_picture_left_on_the_track_keeps_its_settings(self):
        """v2's track has a still picture later on, which stays: its settings do too, and v2 goes back there."""
        for how in ("grouped", "moved in"):
            p = self.late(self.scene(v2=self.full("e1")), "tv2")
            edit.find(p, "late")[1]["type"] = "image"
            was, tracks = self.each(p), self.listed(p)
            g = edit.make_group(p, p, ["a1", "v1"] + (["v2"] if how == "grouped" else []))
            if how != "grouped":
                edit.move_into_group(p, p, ["v2"], g["id"])
            self.assertEqual(edit._channel(edit.track_by_id(p, "tv2")), edit._channel(tracks[1]), how)
            self.each_same(self.each(p), was, how)
            edit.ungroup(p, p, g["id"])
            self.assertEqual(self.listed(p), tracks, how)

    def test_moved_in_from_a_soloed_track(self):
        """It was silent all over, in the group and out of it again."""
        for more in (False, True):
            p = self.scene(a2={"solo": True})
            p = self.late(p, "ta2") if more else p
            g = edit.make_group(p, p, ["a1", "v1"])
            self.assertAlmostEqual(sg.rms(self.heard(p)), 0.1768, 3)
            told = {}
            edit.move_into_group(p, p, ["a2"], g["id"], told=told)
            self.clean(p)
            self.assertTrue(told["solo"] and edit.find(p, g["id"])[0]["solo"])
            self.assertEqual(bool(edit.track_by_id(p, "ta2").get("solo")), more)
            want = self.heard(self.soloed(self.scene(), ["a1", "a2", "v1"]))
            self.same(self.heard(p)[:48000], want[:48000], "in")
            edit.move_out_of_group(p, p, ["a2"])
            self.same(self.heard(p)[:48000], want[:48000], "out")
            self.clean(p)
            for t in p["tracks"]:
                t.pop("solo", None)
            self.assertGreater(min(sg.rms(x, 0.2, 0.8) for k, x in self.each(p).items() if k != "late"), 0.1)

    def test_moved_in_from_a_bus_and_out(self):
        """In the group it goes out as the group does; out of it, into its own bus again."""
        for cid, kind in (("a2", "audio"), ("v2", "video")):
            with self.subTest(cid):
                p = self.bused(**{cid: {"routes": self.TO_BUS, "gain": 0.8}})
                was = self.heard(p)
                g = edit.make_group(p, p, ["a1", "v1"])
                told = {}
                edit.move_into_group(p, p, [cid], g["id"], told=told)
                self.assertEqual(told["bus"], ["master"])
                self.clean(p)
                self.same(self.heard(p), self.heard(self.scene(**{cid: {"gain": 0.8}})), "in")
                edit.move_out_of_group(p, p, [cid])
                self.same(self.heard(p), was, "out")
                self.assertEqual(edit.find(p, cid)[0]["routes"], self.TO_BUS)

    def test_moved_out_of_a_soloed_group_in_a_bus(self):
        p = self.bused()
        g = edit.make_group(p, p, ["a1", "a2", "v1"])
        edit.find(p, g["id"])[0]["solo"] = True
        was = self.heard(p)
        edit.move_out_of_group(p, p, ["a2", "v1"])
        self.same(self.heard(p), was, "soloed")

    def test_a_second_sound_moved_in_does_not_go_through_the_first_ones_fader(self):
        """One sound in the group, on its own track: its fader stays there - until another comes in."""
        p = self.scene(v2=self.full("e1"))
        g = edit.make_group(p, p, ["v2"])
        was = self.each(p)
        edit.move_into_group(p, p, ["a1"], g["id"])
        self.each_same(self.each(p), was, "in")
        self.plain(edit.find(p, g["id"])[0])
        edit.ungroup(p, p, g["id"])
        self.each_same(self.each(p), was, "ungrouped")

    # -- 刪除 ------------------------------------------------------------------------------------------------------------------
    def tracks_only(self, p):
        return [{k: v for k, v in t.items() if k != "clips"} for t in p["tracks"]]

    def test_a_group_deleted_gives_the_tracks_their_settings_back(self):
        on = {"v2": self.full("e1"), "a1": dict(self.full("e2"), muted=True), "a2": {"gain": keys((0.1, 0.2), (0.9, 1.0)), "routes": self.TO_BUS}}
        for start in (0.0, 0.3):
            for gone in (lambda p, i: edit.delete_many(p, [i]), lambda p, i: edit.delete(p, i), lambda p, i: edit.ripple_delete(p, [i])):
                p = self.bused(start=start, **on)
                tracks = self.tracks_only(p)
                g = edit.make_group(p, p, ["a1", "a2", "v2"])
                self.assertNotEqual(self.tracks_only(p), tracks)
                gone(p, g["id"])
                self.assertEqual(self.tracks_only(p), tracks)
                for cid, path, kind in (("a1", self.low, "audio"), ("a2", self.high, "audio"), ("v2", self.high, "video")):
                    edit.track_by_id(p, "t" + cid)["clips"].append(self.clip(cid, path, kind, start))
                p = project.link(p)
                self.same(self.heard(p), self.heard(self.bused(start=start, **on)), "clips put there are heard as before")

    def test_deleted_a_track_changed_or_gone_is_left_alone(self):
        p = self.scene(v2={"gain": 0.5}, a1={"gain": 0.4}, a2={"gain": 0.3})
        g = edit.make_group(p, p, ["a1", "a2", "v2"])
        edit.track_by_id(p, "ta1")["gain"] = 0.9
        edit.delete_track(p, "ta2")
        edit.delete_many(p, [g["id"]])
        self.assertEqual([(t["id"], t.get("gain", 1.0)) for t in p["tracks"]], [("tv1", 1.0), ("tv2", 0.5), ("ta1", 0.9)])

    def test_deleted_with_the_track_it_is_on(self):
        p = self.scene(v2={"gain": 0.5}, a1={"gain": 0.4})
        edit.make_group(p, p, ["a1", "v2"])
        edit.delete_tracks(p, ["tv2"])
        self.assertEqual([(t["id"], t.get("gain", 1.0)) for t in p["tracks"]], [("tv1", 1.0), ("ta1", 0.4), ("ta2", 1.0)])

    def test_deleted_the_track_made_for_it_goes(self):
        p = self.scene(a1={"gain": 0.5, "solo": True}, a2={"solo": True})
        tracks = self.tracks_only(p)
        g = edit.make_group(p, p, ["a1", "a2"])
        self.assertEqual(len(p["tracks"]), 5)
        edit.delete_many(p, [g["id"]])
        self.assertEqual(self.tracks_only(p), tracks)

    def test_only_the_last_of_several_gives_them_back(self):
        """Cut in two, or shown twice: as long as one is left, the settings are in it."""
        p = self.scene(v2={"gain": 0.5}, a1={"gain": 0.4})
        g = edit.make_group(p, p, ["a1", "v2"])
        half = edit.split(p, g["id"], S // 2)
        p = project.link(p)
        edit.delete_many(p, [g["id"]])
        self.plain(edit.track_by_id(p, "ta1"))
        self.plain(edit.track_by_id(p, "tv2"))
        edit.delete_many(p, [half["id"]])
        self.assertEqual([edit.track_by_id(p, t)["gain"] for t in ("tv2", "ta1")], [0.5, 0.4])

    def test_deleted_with_groups_in_groups(self):
        """However deep it was, and whatever became of the groups between: the settings are back where they came from."""
        def apart_inside(p, g, h):                               # (its clips are the outer group's then)
            edit.ungroup(p, p, g["id"])
            edit.delete_many(p, [h["id"]])

        def outer_apart(p, g, h):                                # (ta1's way back is through the track the outer group is on)
            edit.delete_many(p, [g["id"]])
            edit.ungroup(p, p, h["id"])

        def compound(p, g, h):
            edit.delete_compound(p, h["compound_id"], force=True)

        def inner_compound(p, g, h):
            edit.delete_compound(p, g["compound_id"], force=True)
            edit.delete_many(p, [h["id"]])
        for how in (apart_inside, outer_apart, compound, inner_compound):
            for picked in (["a1", "v2"], ["v2"]):
                with self.subTest((how.__name__, picked)):
                    p = self.scene(v2={"gain": 0.5}, a1={"gain": 0.4})
                    tracks = self.tracks_only(p)
                    g = edit.make_group(p, p, picked)
                    h = edit.make_group(p, p, [g["id"]])
                    how(p, g, h)
                    self.assertEqual(self.tracks_only(p), tracks)

    def test_cut_it_keeps_them(self):
        """Cut out and pasted, each clip goes through its settings once."""
        p = self.scene(v2={"gain": 0.5}, a1={"gain": 0.4})
        was = self.heard(p)
        g = edit.make_group(p, p, ["a1", "v2"])
        held = edit.copy_clips(p, [g["id"]])
        edit.delete_many(p, [g["id"]], kept=True)
        self.plain(edit.track_by_id(p, "tv2"))
        edit.paste_clips(p, p, held, 0)
        self.same(self.heard(project.link(p)), was, "pasted")

    def test_copied_deleted_and_pasted(self):
        """Its tracks had their settings back when it was deleted: pasted onto them, each clip goes through them once."""
        fade = {"gain": keys((0.1, 0.2), (0.9, 1.0))}
        for at in (0, S // 2):
            for on in ({"v2": {"gain": 0.5}, "a1": self.full("e1")}, {"v2": fade, "a1": fade}, {"a1": {"solo": True, "gain": 0.5}}, {"v2": {"muted": True}}):
                with self.subTest((at, on)):
                    p = self.scene(**on)
                    g = edit.make_group(p, p, ["a1", "v2"])
                    want, tracks = self.heard(p, 1.0), self.tracks_only(p)
                    held = edit.copy_clips(p, [g["id"]])
                    edit.delete_many(p, [g["id"]])
                    self.assertNotEqual(self.tracks_only(p), tracks)
                    edit.paste_clips(p, p, held, at)
                    p = project.link(p)
                    self.assertEqual(self.tracks_only(p), tracks)
                    for t in p["tracks"]:                                     # (the ones not in it begin where they did)
                        if at and not any(project.is_group(c) for c in t["clips"]):
                            for c in t["clips"]:
                                c["start_us"] += at
                    got = self.heard(p, 1.5)[at * 48000 // S:]
                    self.same(got[:48000], want[:len(got[:48000])], "pasted")

    # -- what is told, and 取消群組裡的靜音 ------------------------------------------------------------------------------------
    def test_what_is_told(self):
        lfo = {"expr": {"gain": "value - 30"}}
        for on, want in (({}, {}), ({"v2": {"gain": 0.5}}, {"moved": True}), ({"a1": {"solo": True}}, {"solo": True}),
                         ({"a1": {"solo": True}, "v2": {"solo": True}}, {}),
                         ({"v2": {"routes": self.TO_BUS}}, {"bus": ["b1"]}), ({"a1": {"routes": self.TO_BUS}}, {"bus": ["master"]}),
                         ({"a1": {"routes": self.TO_BUS}, "v2": {"output": "b1"}}, {}), ({"v2": lfo}, {"expr": True}), ({"a1": lfo}, {"expr": True}),
                         ({"a1": {"solo": True, "gain": 0.5}, "v2": {"routes": []}}, {"solo": True, "moved": True, "bus": []})):
            with self.subTest(on):
                p, told = self.bused(**on), {}
                edit.make_group(p, p, ["a1", "v2"], told=told)
                self.assertEqual(told, want)
        p, told = self.bused(v2=dict(lfo, gain=0.5, solo=True)), {}
        edit.make_group(p, p, ["v2"], told=told)                                 # (alone: all as it was)
        self.assertEqual(told, {})

    def test_what_is_muted_in_a_group_can_be_heard_again(self):
        p = self.scene(a1={"muted": True}, v2={"muted": keys((0.0, True))}, a2={"gain": 0.5})
        g = edit.make_group(p, p, ["a1", "v2"])
        outer = edit.make_group(p, p, [g["id"], "a2"])
        self.assertTrue(edit.muted_inside(p, [outer["id"]]))
        edit.unmute_inside(p, [outer["id"]])
        self.assertFalse(edit.muted_inside(p, [outer["id"]]))
        want = self.heard(self.scene(a2={"gain": 0.5}))
        self.same(self.heard(p), want, "in the groups")
        edit.ungroup_many(p, p, [outer["id"], g["id"]])
        self.same(self.heard(p), want, "ungrouped")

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
