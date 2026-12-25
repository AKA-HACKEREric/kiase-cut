"""What a track does to the sound on it - 靜音, 推桿, 聲像, its effects, with their keyframes - goes along as its clips are put in a
group, taken out of it, moved in and moved out: the mix is the same, sample by sample. It is moved, not copied: a track left empty has
none of it any more. 獨奏 and the buses are the level's: never in a group, 獨奏 on the group's own track (all of it is heard then)."""
import copy
import json
import os
import sys
import tempfile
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

    def test_pasted_back_what_a_track_does_of_its_own_stays(self):
        """Nothing is guessed from what a track does now: cut, no track had anything given back; copied and deleted, only what was given is
        taken again. (the tracks before the group, what is picked, then done by hand, moved a row down)"""
        solo, half = {"solo": True}, {"gain": 0.5}
        for what, on, picked, then, row in (
                ("soloed by hand after the group was made", {}, ["a1"], ("ta1", solo), 0),
                ("the picture's track is soloed, not the sound's", {"v2": solo}, ["v2", "a1"], None, 0),
                ("a fader moved by hand to where it was before", {"a1": half}, ["a1"], ("ta1", half), 0),
                ("the soloed group was moved to another track", {"v2": solo}, ["v2"], None, 1),
                ("a setting in the group and one on the track it is on", {"v2": {"muted": True}}, ["v2"], (None, half), 0)):
            for kept in (True, False):
                with self.subTest(what, kept=kept):
                    p = self.scene(**on)
                    g = edit.make_group(p, p, picked)
                    if then:
                        (edit.track_by_id(p, then[0]) if then[0] else g["tracks"][0]).update(then[1])
                    if row:
                        edit.delete_many(p, ["v1"])
                        edit.move_many(p, [g["id"]], 0, row)
                    project.link(p)
                    was, tracks = self.heard(p), self.does(p)
                    held = edit.copy_clips(p, [g["id"]])
                    edit.delete_many(p, [g["id"]], kept=kept)
                    edit.paste_clips(p, p, held, g["start_us"])
                    self.same(self.heard(project.link(p)), was, "pasted")
                    self.assertEqual(self.does(p), tracks)

    def test_beside_a_picture_the_track_stays_soloed(self):
        """Deleted, as a clip would be that was not in a group: the track's 獨奏 stays; and pasted back it is heard as before."""
        p = self.scene(v2={"solo": True})
        edit.track_by_id(p, "tv2")["clips"].append({"id": "s", "type": "shape", "name": "s", "start_us": 5 * S, "duration_us": S,
                                                    "shape": {"kind": "rect", "w": 0.5, "h": 0.5}, "transform": {}})
        g = edit.make_group(p, p, ["v2"])
        was, held = self.heard(p), edit.copy_clips(p, [g["id"]])
        edit.delete_many(p, [g["id"]])
        self.assertTrue(edit.track_by_id(p, "tv2").get("solo"))
        edit.paste_clips(p, p, held, 0)
        self.assertTrue(edit.track_by_id(p, "tv2").get("solo"))
        self.same(self.heard(project.link(p)), was, "pasted")

    def test_a_group_deleted_leaves_a_track_its_own_solo(self):
        """獨奏 goes back with the settings, or stays: what was silent is not heard all of a sudden."""
        p = self.scene(v2={"solo": True})
        edit.delete_many(p, ["v1"])
        g = edit.make_group(p, p, ["a1"])                             # (on a track of its own, moved onto the soloed one's place)
        edit.delete_many(p, ["v2"])
        host = next(t for t in p["tracks"] if any(c is g for c in t["clips"]))
        host["clips"].remove(g)
        edit.track_by_id(p, "tv2")["clips"].append(g)
        edit.track_by_id(p, "ta1")["clips"].append(self.clip("b", self.low, "audio", 2.0))
        project.link(p)
        edit.delete_many(p, [g["id"]])
        self.assertEqual([t["id"] for t in p["tracks"] if t.get("solo")], ["tv2"])

    def test_moved_in_and_out_there_is_no_track_more(self):
        """Two sounds of tracks that do the same, one of them in a group: the other, moved in and out, is on its own track again."""
        p = self.scene(a1={"gain": 0.5}, a2={"gain": 0.5})
        edit.find(p, "a2")[1]["start_us"] = 2 * S
        edit.track_by_id(p, "ta1")["clips"].append(self.clip("b", self.low, "audio", 2.0))
        project.link(p)
        g = edit.make_group(p, p, ["a1"])
        tracks, was = self.listed(p), self.heard(p)
        edit.move_into_group(p, p, ["a2"], g["id"])
        self.assertEqual([ct.get("home") for ct in g["tracks"]], ["ta1", "ta2"])
        edit.move_out_of_group(p, p, ["a2"])
        self.assertEqual(self.listed(p), tracks)
        self.same(self.heard(p), was, "in and out")

    def test_moved_in_earlier_the_copy_of_a_copy_stays(self):
        """The group is shown by a group that is there twice: that clip's content moves on once, not once for each of the two."""
        p = self.scene()
        edit.delete_many(p, ["v1", "v2"])
        edit.find(p, "a1")[1]["start_us"] = S
        project.link(p)
        g = edit.make_group(p, p, ["a1"])
        copy_ = edit.duplicate_clips(p, p, [g["id"]])[0]
        around = edit.make_group(p, p, [copy_["id"]])
        edit.duplicate_clips(p, p, [around["id"]])
        edit.move_into_group(p, p, ["a2"], g["id"])
        copy_ = edit.find(p, copy_["id"])[1]
        self.assertEqual((g["source_start_us"], copy_["source_start_us"]), (0, S))

    def test_moved_into_the_group_round_it_from_one_shown_twice(self):
        """The time and the settings are those of one and the same place."""
        p = self.scene(a1={"gain": keys((0.0, 0.2), (1.0, 1.0))})
        edit.delete_many(p, ["v1", "v2"])
        g = edit.make_group(p, p, ["a1"])
        edit.duplicate_clips(p, p, [g["id"]])
        around = edit.make_group(p, p, [g["id"]])
        edit.move_into_group(p, p, ["a1"], around["id"])
        t, c = edit.find(p, "a1")
        self.assertEqual((edit.abs_starts(p)["a1"] - c["start_us"], [k[0] for k in t["gain"]["keys"]]), (0, [0, S]))

    def test_pasted_back_it_is_soloed_though_its_tracks_are_gone(self):
        """The track its sound came from was deleted, and the one made for the group went with it: 獨奏 comes back with the group."""
        p = self.scene(a1={"solo": True})
        g = edit.make_group(p, p, ["a1"])
        edit.delete_track(p, "ta1")
        project.link(p)
        was, held = self.heard(p), edit.copy_clips(p, [g["id"]])
        edit.delete_many(p, [g["id"]])
        self.assertFalse([t for t in p["tracks"] if t.get("solo")])
        edit.delete_many(p, ["v2"])                                   # (room for it on a track)
        edit.paste_clips(p, p, held, 0)
        self.same(self.heard(project.link(p)), was, "pasted")

    def test_what_was_given_back_is_not_taken_twice_nor_when_it_was_changed(self):
        p = self.scene(a1={"gain": 0.4})
        g = edit.make_group(p, p, ["a1", "v2"])
        held = edit.copy_clips(p, [g["id"]])
        edit.delete_many(p, [g["id"]])
        edit.track_by_id(p, "ta1")["gain"] = 0.9                      # (by hand: it is the user's)
        edit.paste_clips(p, p, held, 0)
        self.assertEqual(edit.track_by_id(p, "ta1")["gain"], 0.9)
        edit.track_by_id(p, "ta1")["gain"] = 0.4
        q = self.scene(a1={"gain": 0.4})
        g = edit.make_group(q, q, ["a1", "v2"])
        held = edit.copy_clips(q, [g["id"]])
        edit.delete_many(q, [g["id"]])
        edit.paste_clips(q, q, held, 0)
        self.plain(edit.track_by_id(q, "ta1"))
        edit.track_by_id(q, "ta1")["gain"] = 0.4                      # (once more, by hand)
        edit.paste_clips(q, q, held, 3 * S)
        self.assertEqual(edit.track_by_id(q, "ta1")["gain"], 0.4)

    # -- a setting in the group and the same one on the track it is on: one track does both when the clip is out of it ------------------
    LINE = {"keys": [[int(0.1 * S), 0.2, 0.0, 0.0, 0.0, 0.0], [int(0.9 * S), 1.0, 0.0, 0.0, 0.0, 0.0]]}
    DOWN = {"keys": [[int(0.4 * S), 1.0, 0.0, 0.0, 0.0, 0.0], [int(0.7 * S), 0.3, 0.0, 0.0, 0.0, 0.0]]}
    EASED = {"keys": [[int(0.1 * S), 0.2, 0.0, 0.0, 0.4 * S, 0.0], [int(0.6 * S), 1.0, -0.1 * S, 0.0, 0.0, 0.0]]}
    LATER = {"keys": [[int(0.6 * S), 1.0, 0.0, 0.0, 0.1 * S, 0.0], [int(0.9 * S), 0.1, -0.2 * S, 0.0, 0.0, 0.0]]}
    ACROSS = {"keys": [[int(0.1 * S), -0.8, 0.0, 0.0, 0.0, 0.0], [int(0.9 * S), 0.8, 0.0, 0.0, 0.0, 0.0]]}
    BOTH = (("two 聲像", {"pan": 0.6}, {"pan": -0.5}), ("the same 聲像", {"pan": 0.6}, {"pan": 0.6}), ("one of them moves", {"pan": ACROSS}, {"pan": 0.6}),
            ("both move", {"pan": ACROSS}, {"pan": EASED}), ("two faders", {"gain": LINE}, {"gain": DOWN}),
            ("two eased ones, one after the other", {"gain": EASED}, {"gain": LATER}),
            ("an effect of one id in both", {"sound_effects": [sg.fx("gain", "e1", gain=-3.0)], "pan": 0.2}, {"sound_effects": [sg.fx("gain", "e1", gain=-4.0)], "pan": 0.2}),
            ("all at once", {"gain": LINE, "pan": ACROSS, "sound_effects": [sg.fx("gain", "e1", gain=-3.0)]}, {"gain": DOWN, "pan": -0.5}))

    def on_a_track_that_does(self, inner, outer):
        """a1 (inner) in a group that was put on a track of its own that does `outer`. (the project, the group)"""
        p = self.scene(a1=copy.deepcopy(inner))
        edit.delete_many(p, ["v1", "v2", "a2"])
        g = edit.make_group(p, p, ["a1"])
        edit.find(p, g["id"])[0].update(copy.deepcopy(outer))
        return project.link(p), g

    def test_out_of_the_group_one_track_does_what_two_did(self):
        def other_project(p, g):
            q = self.other()
            q["tracks"][0]["clips"].clear()
            q["tracks"][0].update({k: copy.deepcopy(v) for k, v in edit.find(p, g["id"])[0].items() if k in ("gain", "pan", "muted", "sound_effects")})
            new = edit.paste_clips(q, q, edit.copy_clips(p, [g["id"]], p), 0)[0]
            edit.ungroup(q, q, new["id"])
            return q

        def deleted(p, g):                                         # (its track has them: a sound put on it is heard as the one in the group)
            clip = json.loads(json.dumps(edit.find(p, "a1")[1]))
            edit.delete_many(p, [g["id"]])
            edit.track_by_id(p, "ta1")["clips"].append(clip)
            return p
        for name, inner, outer in self.BOTH:
            for how in (lambda p, g: edit.ungroup(p, p, g["id"]) and p, lambda p, g: edit.move_out_of_group(p, p, ["a1"]) and p, other_project, deleted):
                with self.subTest(name):
                    p, g = self.on_a_track_that_does(inner, outer)
                    was = self.heard(p)
                    p = project.link(how(p, g))
                    self.assertFalse([c for t in p["tracks"] for c in t["clips"] if project.is_group(c) and any(ct["clips"] for ct in c["tracks"])])
                    self.same(self.heard(p), was, name)
                    for t in p["tracks"]:
                        ids = [e["id"] for e in t.get("sound_effects", ())]
                        self.assertEqual(len(ids), len(set(ids)))

    def test_a_sound_moved_in_does_not_go_through_what_moves_there(self):
        for name, inner, outer in self.BOTH:
            with self.subTest(name):
                p, g = self.on_a_track_that_does(inner, outer)
                edit.add_track(p, "audio")["clips"].append(self.clip("b", self.high, "audio"))
                project.link(p)
                was = self.heard(p)
                edit.move_into_group(p, p, ["b"], g["id"])
                self.assertEqual(sum(len(ct["clips"]) for ct in g["tracks"]), 2)
                self.same(self.heard(p), was, name)

    def test_two_faders_that_no_curve_can_be(self):
        """Both move at a time, one of them eased: refused, and nothing is changed; deleted, the track has what it did itself."""
        for inner, outer in ((self.EASED, self.LINE), (self.LINE, self.EASED), (dict(self.LINE, extrap="loop"), self.DOWN)):
            for how in (lambda p, g: edit.ungroup(p, p, g["id"]), lambda p, g: edit.move_out_of_group(p, p, ["a1"]),
                        lambda p, g: edit.move_into_group(p, p, ["b"], g["id"])):
                p, g = self.on_a_track_that_does({"gain": inner}, {"gain": outer})
                edit.add_track(p, "audio")["clips"].append(self.clip("b", self.high, "audio"))
                project.link(p)
                h, was = edit.History(p), project.dumps(p)
                with self.assertRaisesRegex(edit.EditError, "推桿都有動畫"):
                    h.do("x", lambda q: how(q, edit.find(q, g["id"])[1]))
                self.assertEqual(json.loads(project.dumps(p)), json.loads(was))
            p, g = self.on_a_track_that_does({"gain": inner}, {"gain": outer})
            edit.delete_many(p, [g["id"]])
            self.assertEqual(edit.track_by_id(p, "ta1")["gain"], inner)

    def test_without_a_sound_nothing_is_joined_another_way(self):
        """Pictures in groups on tracks with settings: what comes out is as ever, and nothing is refused."""
        for on, want in (({"pan": 0.6}, {"pan": 0.6}), ({"gain": self.EASED}, None)):
            p = project.new(1920, 1080, 30.0)
            shape = {"type": "shape", "shape": {"kind": "rect", "w": 0.5, "h": 0.5}, "transform": {}, "duration_us": S}
            p["tracks"] = [{"id": f"t{i}", "kind": "video", "name": str(i), "clips": [dict(copy.deepcopy(shape), id=f"s{i}", name=f"s{i}", start_us=0)],
                            **copy.deepcopy(on)} for i in range(2)]
            project.link(p)
            inner = [edit.make_group(p, p, [f"s{i}"]) for i in range(2)]
            g = edit.make_group(p, p, [c["id"] for c in inner])
            edit.find(p, g["id"])[0].update(copy.deepcopy(on))
            edit.ungroup(p, p, g["id"])
            self.assertFalse([t for t in p["tracks"] if "sound_effects" in t])
            if want:
                self.assertTrue(all(t.get("pan", 0.6) == 0.6 for t in p["tracks"]))

    def test_a_sounds_track_among_the_pictures_is_not_in_their_way(self):
        """A picture goes back to its track, whatever sound is on one between."""
        p = self.scene()
        edit.delete_many(p, ["a2"])
        order = {t["id"]: t for t in p["tracks"]}
        p["tracks"][:] = [order[i] for i in ("tv1", "ta1", "tv2", "ta2")]
        edit.find(p, "v2")[1]["start_us"] = 2 * S
        project.link(p)
        tracks = self.listed(p)
        g = edit.make_group(p, p, ["v1", "v2"])
        edit.ungroup(p, p, g["id"])
        self.assertEqual(self.listed(p), tracks)

    def test_deleted_in_two_places_the_track_has_what_it_did_on_its_own(self):
        """The group and a copy on a track that does more: the settings are back as they were in the first of the two."""
        p = self.scene(v1={"pan": 0.6}, a1={"gain": 0.4})
        edit.delete_many(p, ["v1"])
        g = edit.make_group(p, p, ["v2", "a1"])
        around = edit.make_group(p, p, [g["id"]])
        new = edit.duplicate_clips(p, p, [around["id"]])[0]
        edit.find(p, new["id"])[0]["clips"].remove(new)
        edit.track_by_id(p, "tv1")["clips"].append(new)
        project.link(p)
        edit.delete_many(p, [g["id"]])
        self.assertEqual({k: v for k, v in edit.track_by_id(p, "ta1").items() if k in ("gain", "pan")}, {"gain": 0.4})

    def test_deleted_from_a_group_in_a_group_on_another_track(self):
        """The track in the outer group that the sound was on is empty: the settings are those that go with the sound."""
        p = self.scene(a1={"pan": -0.5}, v1={"muted": True})
        edit.delete_many(p, ["v1"])
        g = edit.make_group(p, p, ["a1"])
        edit.make_group(p, p, ["a1"])
        edit.find(p, g["id"])[0]["clips"].remove(g)
        edit.track_by_id(p, "tv1")["clips"].append(g)
        project.link(p)
        edit.delete_many(p, [g["id"]])
        self.assertEqual({k: v for k, v in edit.track_by_id(p, "ta1").items() if k in ("pan", "muted")}, {"pan": -0.5, "muted": True})

    def test_a_copy_of_the_group_it_was_deleted_from_takes_nothing(self):
        """The group round it is there still: copied, it is not the one that was deleted."""
        p = self.scene(a1={"gain": 0.4})
        g = edit.make_group(p, p, ["a1", "v2"])
        around = edit.make_group(p, p, [g["id"]])
        edit.delete_many(p, [g["id"]])
        self.assertEqual(edit.track_by_id(p, "ta1")["gain"], 0.4)
        edit.duplicate_moved(p, p, [around["id"]], 0, 1)
        self.assertEqual(edit.track_by_id(p, "ta1")["gain"], 0.4)

    def test_what_was_given_back_is_not_in_a_file(self):
        p = self.scene(a1={"gain": 0.4})
        g = edit.make_group(p, p, ["a1", "v2"])
        edit.delete_many(p, [g["id"]])
        self.assertIn("given_back", project.dumps(p))                 # (an undo has it)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.kiasecut.json")
            project.save(p, path)
            with open(path, encoding="utf-8") as fh:
                self.assertNotIn("given_back", fh.read())

    # -- pasted somewhere else, and tracks that get the id of one that is gone ------------------------------------------------
    ON = {"gain": 0.5, "muted": True}

    def pair(self, on=None, start=0.0):
        """v on the video track t0, a on the audio track t1, which does `on`; in a group. (the project, the group)"""
        p = project.new(1920, 1080, 30.0)
        p["tracks"] = [{"id": "t0", "kind": "video", "name": "video 1", "clips": [self.clip("v", self.low, "video", start)]},
                       {"id": "t1", "kind": "audio", "name": "audio 1", "clips": [self.clip("a", self.high, "audio", start)],
                        **copy.deepcopy(self.ON if on is None else on)}]
        project.refresh_duration(p)
        project.link(p)
        return p, edit.make_group(p, p, ["v", "a"])

    def does(self, p):
        """[what each track does], of the open timeline."""
        return [{k: v for k, v in t.items() if k not in ("id", "kind", "name", "clips", "made_for")} for t in p["tracks"]]

    def cut(self, p, g):
        held = edit.copy_clips(p, [g["id"]])
        edit.delete_many(p, [g["id"]], kept=True)
        return held

    def other(self, on=None):
        """Another project: a video of its own on t0, t1 empty."""
        q = project.new(1920, 1080, 30.0)
        q["tracks"] = [{"id": "t0", "kind": "video", "name": "video 1", "clips": [self.clip("w", self.low, "video")]},
                       {"id": "t1", "kind": "audio", "name": "audio 1", "clips": [], **copy.deepcopy(on or {})}]
        project.refresh_duration(q)
        return project.link(q)

    def test_cut_and_pasted_on_another_timeline(self):
        """The t1 there is not the one its sound came from."""
        for apart in (lambda p, i: edit.delete_many(p, [i]), lambda p, i: edit.ripple_delete(p, [i]), lambda p, i: edit.delete_tracks(p, ["t0"])):
            p, g = self.pair()
            held = self.cut(p, g)
            edit.add_timeline(p)
            new = edit.paste_clips(p, p, held, 0)[0]
            self.assertEqual(self.does(p), [{}, {}], "pasted")
            apart(p, new["id"])
            self.assertFalse(any(self.does(p)), "deleted")

    def test_pasted_on_another_timeline_while_the_group_is_on_the_first(self):
        """They show the same: the one that stays gives its track the settings back, when it is deleted."""
        p, g = self.pair()
        held, first = edit.copy_clips(p, [g["id"]]), p["active_timeline"]
        edit.add_timeline(p)
        new = edit.paste_clips(p, p, held, 0)[0]
        edit.delete_many(p, [new["id"]])
        self.assertEqual(self.does(p), [{}, {}])
        edit.open_timeline(p, first)
        edit.delete_many(p, [g["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])

    def test_cut_in_a_compound_and_pasted_there_or_on_the_timeline(self):
        """The open level is a compound's content: its t1 is the one, the timeline's is not."""
        for there in (True, False):
            with self.subTest(there):
                p, _ = self.pair()
                level = p["compounds"][edit.add_compound(p)]
                level["tracks"] = [{"id": "t0", "kind": "video", "name": "video 1", "clips": [self.clip("w", self.low, "video")]},
                                   {"id": "t1", "kind": "audio", "name": "audio 1", "clips": [self.clip("b", self.high)], **self.ON}]
                project.link(p)
                g = edit.make_group(p, level, ["w", "b"])
                held = edit.copy_clips(level, [g["id"]], p)
                edit.delete_many(level, [g["id"]], kept=True)
                to = level if there else p
                new = edit.paste_clips(p, to, held, 2 * S)[0]
                edit.delete_many(to, [new["id"]])
                self.assertEqual((self.does(level), self.does(p)), ([{}, self.ON if there else {}], [{}, {}]))

    def test_a_group_in_a_group_pasted_elsewhere(self):
        """It came from a track of the outer one, that was copied along: deleted, that one has the settings - and no track there."""
        p, g = self.pair()
        h = edit.make_group(p, p, [g["id"]])
        held, q = edit.copy_clips(p, [h["id"]]), self.other()
        new = edit.paste_clips(q, q, held, 2 * S)[0]
        inner = new["tracks"][0]["clips"][0]
        outside = [t["id"] for t in new["tracks"]]
        self.assertEqual([t.get("home") for t in new["tracks"]], [None] * len(outside))
        self.assertLessEqual({t["home"] for t in inner["tracks"] if "home" in t}, set(outside))
        edit.delete_many(q, [new["id"]])
        self.assertEqual(self.does(q), [{}, {}])

    def test_a_group_whose_outer_group_was_copied_with_it_gives_its_settings_back(self):
        """Made in the outer one, deleted and pasted where it was: the tracks have other ids, and still say which came from which."""
        p, h = self.pair()
        g = edit.make_group(p, p, ["v", "a"])                    # (in h: its tracks came from h's, and those from t0 and t1)
        self.assertLessEqual({t["home"] for t in g["tracks"]}, {t["id"] for t in h["tracks"]})
        held = edit.copy_clips(p, [h["id"]])
        edit.delete_many(p, [h["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])
        p["compounds"] = {i: c for i, c in p["compounds"].items() if c.get("fit")}      # (undone, the content is gone too: a copy is made)
        new = edit.paste_clips(p, project.link(p), held, 0)[0]
        self.assertEqual(self.does(p), [{}, {}])
        edit.delete_many(p, [new["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])

    def test_a_new_track_is_not_the_one_that_was_deleted(self):
        p, g = self.pair()
        held = self.cut(p, g)
        edit.delete_track(p, "t1")
        track = edit.add_track(p, "audio")
        self.assertNotEqual(track["id"], "t1")
        new = edit.paste_clips(p, p, held, 0)[0]
        edit.delete_many(p, [new["id"]])
        self.assertEqual(self.does(p), [{}, {}])

    def test_what_was_sent_into_a_deleted_track_does_not_go_into_a_new_one(self):
        for on in ({"routes": [{"to": "t2"}]}, {"output": "t2"}, {"sends": [{"bus": "t2"}]}):
            for bus in (False, True):
                with self.subTest((on, bus)):
                    p, g = self.pair()
                    self.assertEqual(edit.add_track(p, "audio")["id"], "t2")
                    if bus:
                        project.timeline(p)["buses"] = [dict({"id": "b1", "name": "B"}, **on)]
                    else:
                        edit.track_by_id(p, "t1").update(on)
                    edit.delete_track(p, "t2")
                    self.assertNotEqual(edit.add_track(p, "audio")["id"], "t2")

    def test_with_nothing_said_of_it_the_id_is_as_ever(self):
        p, g = self.pair({})
        edit.ungroup(p, p, g["id"])
        edit.delete_track(p, "t0")
        self.assertEqual([edit.add_track(p, "audio")["id"] for _ in range(3)], ["t2", "t3", "t4"])

    def test_pasted_into_another_project_and_deleted_or_ungrouped(self):
        for on in ({}, {"solo": True}, self.ON):
            for start in (0.0, 0.3):
                with self.subTest((on, start)):
                    p, g = self.pair(start=start)
                    held, q = edit.copy_clips(p, [g["id"]]), self.other(on)
                    was = self.listed(q)
                    new = edit.paste_clips(q, q, held, 2 * S)[0]
                    edit.delete_many(q, [new["id"]])
                    self.assertEqual(self.listed(q), was, "deleted")
                    new = edit.paste_clips(q, q, held, 2 * S)[0]
                    sound = next(c["id"] for t in new["tracks"] for c in t["clips"] if c["name"] == "a")
                    edit.ungroup(q, q, new["id"])
                    self.assertEqual({t["id"]: d for t, d in zip(q["tracks"], self.does(q))},
                                     {"t0": {}, "t1": on, **({edit.find(q, sound)[0]["id"]: self.ON} if on != self.ON else {t["id"]: self.ON for t in q["tracks"][2:]})})

    def test_a_copy_takes_nothing_from_a_track_that_does_the_same(self):
        """Ctrl+D, Alt and dragged, pasted: the group was never deleted, what its sound's track does now is its own."""
        for on in (self.ON, {"gain": 0.5, "solo": True}):
            for how in (lambda p, g: edit.duplicate_clips(p, p, [g["id"]]), lambda p, g: edit.duplicate_moved(p, p, [g["id"]], 2 * S),
                        lambda p, g: edit.paste_clips(p, p, edit.copy_clips(p, [g["id"]]), 3 * S)):
                p, g = self.pair({"gain": 0.5})
                edit.track_by_id(p, "t1").update(on)
                was = self.does(p)
                how(p, g)
                self.assertEqual(self.does(p), was)

    def test_copied_deleted_and_pasted_with_a_compound_in_it(self):
        """A group made a compound clip, in a group: that one's content is a compound of its own, but nothing shows it any more once the
        group is deleted - the settings were given back, and are taken again."""
        p, _ = self.pair()
        for _ in range(2):
            g = edit.make_group(p, p, [next(c["id"] for t in p["tracks"] for c in t["clips"])])
        edit.set_canvas(p, g["compound_id"], True)
        project.link(p)
        h = edit.make_group(p, p, [g["id"]])
        held = edit.copy_clips(p, [h["id"]])
        edit.delete_many(p, [h["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])
        new = edit.paste_clips(p, p, held, 0)[0]
        self.assertFalse(any(self.does(p)), "pasted")
        edit.delete_many(p, [new["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])

    def test_in_a_compound_that_is_on_no_timeline(self):
        """The open level counts, wherever it is: copied, deleted and pasted there the settings are taken again, copied only they are not."""
        p, _ = self.pair()
        level = p["compounds"][edit.add_compound(p)]
        level["tracks"] = [{"id": "t0", "kind": "video", "name": "video 1", "clips": [self.clip("w", self.low, "video")]},
                           {"id": "t1", "kind": "audio", "name": "audio 1", "clips": [self.clip("b", self.high)], **self.ON}]
        project.link(p)
        g = edit.make_group(p, level, ["w", "b"])
        edit.track_by_id(level, "t1").update(self.ON)                 # (its own again, by hand)
        for how in (lambda: edit.duplicate_clips(p, level, [g["id"]]), lambda: edit.duplicate_moved(p, level, [g["id"]], 3 * S),
                    lambda: edit.paste_clips(p, level, edit.copy_clips(level, [g["id"]], p), 5 * S)):
            new = how()
            self.assertEqual(self.does(level), [{}, self.ON])
            edit.delete_many(level, [c["id"] for c in new])
        edit.track_by_id(level, "t1").pop("gain")
        edit.track_by_id(level, "t1").pop("muted")
        held = edit.copy_clips(level, [g["id"]], p)
        edit.delete_many(level, [g["id"]])
        self.assertEqual(self.does(level), [{}, self.ON])
        edit.paste_clips(p, level, held, 0)
        self.assertEqual(self.does(level), [{}, {}])

    def test_copied_inside_a_group(self):
        """Alt and dragged there: the copies go into that group, whatever level that is of."""
        p, g = self.pair()
        h = edit.make_group(p, p, [g["id"]])
        edit.duplicate_moved(p, p, [g["id"]])
        self.assertEqual(sum(len(t["clips"]) for t in h["tracks"]), 2)
        self.assertEqual(self.does(p), [{}, {}])
        edit.delete_many(p, [h["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])

    def test_a_payload_that_does_not_say_where_it_is_from(self):
        """One made before, or read from the system clipboard: pasted, as on its own level."""
        p, g = self.pair()
        held = edit.copy_clips(p, [g["id"]])
        held.pop("from")
        edit.delete_many(p, [g["id"]])
        new = edit.paste_clips(p, p, held, 0)[0]
        self.assertEqual(self.does(p), [{}, {}])
        edit.delete_many(p, [new["id"]])
        self.assertEqual(self.does(p), [{}, self.ON])
        self.assertNotIn("from", edit.copy_clips({"tracks": p["tracks"]}, [edit.add_text(p, 0)["id"]]))      # (a level of no project it knows)

    # -- the settings of two tracks as those of one ---------------------------------------------------------------------------------
    PANS = (-0.5, 0.6, -1.0, 1.0, keys((0.1, -0.8), (0.9, 0.8)), keys((0.3, 1.0), (0.6, -0.4)))
    FADERS = (0.5, keys((0.1, 0.1), (0.9, 1.0)), {"keys": [[S // 10, 1.0, 0.0, 0.0, 300_000, 0.0], [9 * S // 10, 0.2, -300_000, 0.0, 0.0, 0.0]]})

    def two(self, inner, outer):
        """a in a group (its track did `inner`), on a video track that does `outer`. (the project, the group)"""
        p, g = self.pair(inner)
        edit.find(p, g["id"])[0].update(copy.deepcopy(outer))
        return project.link(p), g

    def test_through_two_tracks_and_ungrouped(self):
        """Two pans, two faders with keyframes: one track cannot have both, but it can do the same - or it is refused: two faders that move at
        a time, one of them eased."""
        pairs = [({"pan": a}, {"pan": b}) for a in self.PANS for b in self.PANS] + [({"gain": a}, {"gain": b}) for a in self.FADERS for b in self.FADERS] \
            + [({"pan": a, "gain": self.FADERS[1]}, {"pan": b, "gain": self.FADERS[2]}) for a in self.PANS[1:5:3] for b in self.PANS[::4]]
        for inner, outer in pairs:
            with self.subTest((inner, outer)):
                p, g = self.two(inner, outer)
                was = self.heard(p, 1.0)
                faders = inner.get("gain"), outer.get("gain")
                if self.FADERS[2] in faders and self.FADERS[0] not in faders and None not in faders:
                    self.assertRaises(edit.EditError, edit.ungroup, p, p, g["id"])
                    continue
                edit.ungroup(p, p, g["id"])
                self.same(self.heard(p, 1.0), was, "ungrouped")
                t = next(t for t in p["tracks"] if any(c["name"] == "a" for c in t["clips"]))
                for k in ("gain", "pan"):                                    # (no keyframes but those there were)
                    self.assertLessEqual(len(t[k]["keys"]) if isinstance(t.get(k), dict) else 0, 4, k)

    def test_with_no_sound_at_all_what_is_stored_stays_as_it_was(self):
        """Pictures only (KiaseDesign's documents too): ungrouped, their track has what it always had - the inner pan, the faders' keyframes."""
        for pages in (False, True):
            with self.subTest(pages):
                p = project.new(1920, 1080, 30.0)
                p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": [dict(self.clip("i", self.low, "video"), type="image")]}]
                if pages:
                    p["pages"] = []
                project.link(p)
                g = edit.make_group(p, p, ["i"])
                h = edit.make_group(p, p, [g["id"]])
                edit.track_by_id(p, "t0").update(pan=-0.5, gain=keys((0, 0.5), (1, 1.0)))
                h["tracks"][0].update(pan=0.6, gain=keys((0, 1.0), (0.5, 0.2)))
                edit.ungroup(p, p, h["id"])
                t = edit.find(p, g["id"])[0]
                self.assertEqual((t["pan"], [k[:2] for k in t["gain"]["keys"]]), (0.6, [[0, 0.5], [S // 2, 0.75 * 0.2], [S, 1.0 * 0.2]]))

    def test_a_sound_moved_into_a_group_on_a_panned_track(self):
        """What the group's track does goes into the group, to a sound that is panned there already; the other one does not go through it."""
        p = self.scene(a1={"pan": 0.6}, a2={"gain": self.FADERS[1]})
        g = edit.make_group(p, p, ["a1", "v1"])
        edit.find(p, g["id"])[0]["pan"] = -0.5
        was = self.each(p)
        edit.move_into_group(p, p, ["a2"], g["id"])
        self.each_same(self.each(p), was, "in")
        edit.ungroup(p, p, g["id"])
        self.each_same(self.each(p), was, "ungrouped")

    # -- a group shown twice: its clips have one id, and it is the first one they are moved from -----------------------------------
    def twice(self, first, second):
        """a1 in a group that is shown at `first` on track low, and at `second` (seconds) on the one over it, each with a fader of its own."""
        p = self.scene()
        p["tracks"] = [{"id": "low", "kind": "video", "name": "low", "clips": [], "gain": 0.5}, {"id": "top", "kind": "video", "name": "top", "clips": [], "gain": 0.8}] \
            + [t for t in p["tracks"] if t["id"] in ("ta1", "ta2")]
        project.link(p)
        g = edit.make_group(p, p, ["a1"])
        copy_ = edit.duplicate_clips(p, p, [g["id"]])[0]
        made = edit.find(p, g["id"])[0]
        made["clips"] = []
        for c, tid, start in ((g, "low", first), (copy_, "top", second)):
            c["start_us"] = int(start * S)
            edit.track_by_id(p, tid)["clips"].append(c)
        p["tracks"].remove(made)
        project.refresh_duration(p)
        return project.link(p), g

    def test_moved_out_it_is_at_the_time_of_the_one_whose_sound_it_has(self):
        for first, second in ((0.5, 2.0), (2.0, 0.5)):
            with self.subTest((first, second)):
                p, _ = self.twice(first, second)
                c = edit.move_out_of_group(p, p, ["a1"])[0]
                self.assertEqual((c["start_us"], edit.find(p, "a1")[0]["gain"]), (int(first * S), 0.5))

    def test_moved_into_another_group_from_one_shown_twice(self):
        for first, second in ((0.5, 2.0), (2.0, 0.5)):
            with self.subTest((first, second)):
                p, _ = self.twice(first, second)
                h = edit.make_group(p, p, ["a2"])
                edit.move_into_group(p, p, ["a1"], h["id"])
                t, c = edit.find(p, "a1")
                self.assertEqual((edit.abs_start(p, "a1"), t["gain"]), (int(first * S), 0.5))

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
