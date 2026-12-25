"""Random scenes put in groups, taken apart, moved in and out and deleted, by the mix that comes out: without 獨奏 a group taken apart
leaves the sound and the tracks as they were; a track in a group never has 獨奏 or a bus; and with every 獨奏 and 靜音 there is to be seen
off - the tracks', and 取消群組裡的靜音 of the groups - every clip is heard.

EveryStep does the same with everything there is to do to a group and its tracks, and looks at each clip by itself after each step
(groupsoundkit.py: what is checked, A to E). The scenes are the same each time. KIASECUT_GROUP_SCENES=20000 runs that many,
KIASECUT_GROUP_SEED=<n> begins with that one (with KIASECUT_GROUP_SCENES=1: that one alone). ReviewNotes: the six cases of the review of
PR #125 (S1, F1 to F6), with its numbers."""
import copy
import json
import os
import random
import sys
import unittest
from collections import Counter
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

import groupsoundkit as kit  # noqa: E402
import test_group_sound as gs  # noqa: E402
import test_soundgraph as sg  # noqa: E402
from kiasecut import edit, project  # noqa: E402

S = gs.S
BUS = [{"id": "b1", "name": "B", "gain": 0.25}]
SCENES = int(os.environ.get("KIASECUT_GROUP_SCENES", "1000"))
FIRST = int(os.environ.get("KIASECUT_GROUP_SEED", "0"))


def groups(tracks):
    """Every group on these tracks and in those."""
    return [c for t in project.all_tracks(tracks) for c in t["clips"] if project.is_group(c)]


class RandomGroups(unittest.TestCase):
    setUpClass, tearDownClass = (classmethod(getattr(gs.GroupSound, n).__func__) for n in ("setUpClass", "tearDownClass"))
    sound, mixer, clip, heard, same, each, clean = (getattr(gs.GroupSound, n) for n in ("sound", "mixer", "clip", "heard", "same", "each", "clean"))

    def scene(self, r, solo, bus):
        """2 - 5 tracks of 1 - 2 clips each, with settings of their own; bus: "all" of them go into one, or "some"."""
        p = project.new(1920, 1080, 30.0)
        p["tracks"], p["buses"] = [], copy.deepcopy(BUS)
        for i in range(r.randint(2, 5)):
            kind, at = "video" if r.random() < 0.6 else "audio", 0
            t = {"id": f"t{i}", "kind": kind, "name": f"n{i}", "clips": []}
            for key, chance, value in (("gain", 0.3, r.choice([0.5, 0.8])), ("muted", 0.15, True), ("pan", 0.2, 0.5), ("solo", 0.25 * solo, True),
                                       ("sound_effects", 0.15, [sg.fx("gain", f"e{i}", gain=-3.0)]),
                                       ("routes", {"all": 1, "some": 0.4}.get(bus, 0), [{"to": "b1"}])):
                if r.random() < chance:
                    t[key] = value
            for j in range(r.randint(1, 2)):
                c = self.clip(f"c{i}{j}", r.choice([self.low, self.high]), kind)
                c["start_us"], c["duration_us"] = at + r.choice([0, S // 5]), r.choice([4, 7]) * S // 10
                at = edit.end(c)
                t["clips"].append(c)
            p["tracks"].append(t)
        if bus == "some":                                        # (and into one another)
            for i, t in enumerate(p["tracks"][1:]):
                if r.random() < 0.2:
                    t["routes"] = [{"to": f"t{r.randint(0, i)}"}]
        p["tracks"].sort(key=lambda t: t["kind"] == "audio")
        project.refresh_duration(p)
        return project.link(p)

    @staticmethod
    def between(p, ids):
        """Whether a picture that is not picked is over one that is and under the topmost one of those: it cannot go back under it."""
        rows = [t["clips"] for t in p["tracks"] if t["kind"] == "video"]
        used = [i for i, row in enumerate(rows) if any(c["id"] in ids for c in row)]
        return any(c["start_us"] < edit.end(q) and q["start_us"] < edit.end(c) for i in used for c in rows[i] if c["id"] in ids
                   for row in rows[i + 1:used[-1] + 1] for q in row if q["id"] not in ids)

    def test_taken_apart_it_is_as_it_was(self):
        met = [0, 0]
        for seed in range(130):
            r = random.Random(seed)
            p = self.scene(r, 0, r.choice(["", "all", "some"]))
            every = [c["id"] for t in p["tracks"] for c in t["clips"]]
            ids = r.sample(every, r.randint(1, min(4, len(every))))
            was, tracks = self.heard(p), json.loads(json.dumps([dict(t, clips=[c["id"] for c in t["clips"]]) for t in p["tracks"]]))
            between = self.between(p, ids)
            met[between] += 1
            with self.subTest(seed=seed, ids=ids, between=between):
                for n in range(2):
                    g = edit.make_group(p, p, ids)
                    self.clean(p)
                    if len({json.dumps(t.get("routes")) for t in p["tracks"]}) == 1:
                        self.same(self.heard(p), was, f"grouped {n}")
                    edit.ungroup(p, p, g["id"])
                    self.same(self.heard(p), was, f"ungrouped {n}")
                    if not between:
                        self.assertEqual([dict(t, clips=[c["id"] for c in t["clips"]]) for t in p["tracks"]], tracks)
        self.assertGreater(min(met), 15)

    def step(self, r, p):
        """One thing done to the project at random; what it was."""
        tops = [c for t in p["tracks"] for c in t["clips"]]
        there = groups(p["tracks"])
        what = r.choice(["group", "group", "ungroup", "in", "in", "out", "delete", "solo", "mute", "gain"])
        if what == "group":
            edit.make_group(p, p, [c["id"] for c in r.sample(tops, r.randint(1, min(3, len(tops))))])
        elif what in ("solo", "mute", "gain"):
            t = r.choice(p["tracks"])
            t.update({"solo": {"solo": not t.get("solo")}, "mute": {"muted": not t.get("muted")}, "gain": {"gain": r.choice([0.5, 1.0])}}[what])
        elif there:
            g = r.choice(there)
            if what == "ungroup":
                edit.ungroup(p, p, g["id"])
            elif what == "in":
                edit.move_into_group(p, p, [r.choice(tops)["id"]], g["id"])
            elif what == "out":
                edit.move_out_of_group(p, p, [r.choice([c for t in g["tracks"] for c in t["clips"]])["id"]])
            elif len(tops) > 2:
                edit.delete_many(p, [g["id"]])
        return what

    def test_whatever_is_done_nothing_is_left_silent(self):
        done = set()
        for seed in range(60):
            r = random.Random(1000 + seed)
            p, steps = self.scene(r, 1, r.choice(["", "all", "some"])), []
            with self.subTest(seed=seed, steps=steps):
                for _ in range(7):
                    try:
                        steps.append(self.step(r, p))
                    except (edit.EditError, IndexError):           # (no room there, a group with nothing in it)
                        continue
                    done.add(steps[-1])
                    p = project.link(p)
                    self.clean(p)
                for t in p["tracks"]:
                    t.pop("solo", None)
                    t.pop("muted", None)
                edit.unmute_inside(p, [c["id"] for t in p["tracks"] for c in t["clips"] if project.is_group(c)])
                for cid, x in self.each(p).items():
                    self.assertGreater(float((x ** 2).mean()) ** 0.5, 0.002, cid)
        self.assertGreaterEqual(len(done), 8)


class EveryStep(kit.Tones):
    def mixed(self, failed):
        """What the mix says of it: [clip: how loud before the last step, and after]."""
        was = self.measured(kit.play(failed.scene, failed.steps[:-1], failed.other).p, 4.5)
        now = self.measured(project.link(json.loads(failed.broken.p)), 4.5)
        told = []
        for name in was:
            if name in now and np.abs(was[name] - now[name]).max() > 0.02:
                side = int(np.abs(was[name] - now[name]).max(0).argmax())          # (left or right, the one that changed more)
                a, b = (x[name][:, side].round(2) for x in (was, now))
                n = np.flatnonzero(np.maximum(a, b))
                told.append(f"mixed: {name}, {('left', 'right')[side]}, from {n[0] / 10} s: {a[n[0]:n[-1] + 1].tolist()} -> {b[n[0]:n[-1] + 1].tolist()}")
        return told

    def test_each_clip_by_itself_after_every_step(self):
        kinds, first, done, met, known = Counter(), {}, Counter(), Counter(), Counter()
        for seed in range(FIRST, FIRST + SCENES):
            world, failed = kit.random_run(seed)
            if failed is not None:
                kinds[failed.kind()] += 1
                first.setdefault(failed.kind(), (seed, failed))
                continue
            done.update(world.done)
            met.update(world.met)
            known.update(world.known)
            if seed % 10 == 0:
                self.agree(world.p, 4.0)
        print(f"[group sound] {SCENES} scenes from {FIRST}: {sum(kinds.values())} failed, {sum(done.values())} steps in the others {dict(done)}; "
              f"known {dict(known)}", file=sys.stderr)
        for kind, n in kinds.most_common():
            with self.subTest(kind=kind):
                seed, failed = first[kind]
                failed = kit.smallest(failed)
                self.fail("\n".join([f"{n} of {SCENES} scenes: {kit.report(failed, seed)}", *self.mixed(failed)]))
        if SCENES >= 1000:                               # (they had it all in them)
            self.assertEqual([m for m in kit.MEET if met[m] < 5], [])
            self.assertEqual([s for s, _ in kit.STEPS if s != "delete_clip" and done[s] < 20], [])

    def test_the_same_scene_again(self):
        """A seed is the same scene and the same steps each time, and its steps played again end the same."""
        for seed in range(FIRST, FIRST + 12):
            runs = [kit.random_run(seed) for _ in range(2)]
            said = [(w.scene, w.steps, project.dumps(w.p)) if w is not None else (f.scene, f.steps, str(f)) for w, f in runs]
            self.assertEqual(said[0], said[1], seed)
            world, failed = runs[0]
            if failed is None:
                again = kit.play(world.scene, world.steps, world.other)
                self.assertEqual([(i.name, i.start, i.total.tolist()) for i in again.now], [(i.name, i.start, i.total.tolist()) for i in world.now])


class Checks(unittest.TestCase):
    """The checks themselves (groupsoundkit): what is as it has to be is not taken for a fault, and what is next to it still is one."""
    LESS = {"sound_effects": [sg.fx("gain", "e0", gain=-4.0)]}
    ELSEWHERE = [("t0", "video", {}, [("x1", "text", 1.1, 0.6)]), ("t1", "video", {}, [("v3", "video", 1.1, 0.4)])]
    BESIDE = [("t0", "video", {"gain": 0.5}, [("v2", "video", 0.0, 0.6), ("v3", "video", 0.6, 0.4)]), ("t4", "audio", {}, [("a5", "audio", 1.0, 0.6)])]
    PANNED = [("t0", "video", {"pan": 0.5}, []), ("t1", "audio", {"pan": kit.keys((0.1, -0.8), (0.9, 0.8))}, [("a0", "audio", 0.0, 0.9)])]
    ROUND = [("t1", "audio", {"pan": 0.6}, [("a0", "audio", 0.2, 0.4)])]
    MUTED = [("t0", "video", {"muted": True}, [("i0", "image", 0.0, 0.9)]), ("t1", "video", {}, []), ("t2", "video", {}, [("v1", "video", 0.0, 0.9)]),
             ("t3", "video", {"muted": True}, []), ("t4", "audio", {}, [("a2", "audio", 0.2, 0.6)])]
    RIPPLE = [("t0", "video", {}, [("v0", "video", 0.0, 0.9)]), ("t2", "video", {}, [("v2", "video", 0.2, 0.4), ("v3", "video", 1.1, 0.4)])]
    STILL = [("t0", "video", LESS, [("i3", "image", 0.0, 0.6), ("s4", "shape", 1.1, 0.6)]), ("t2", "audio", {}, [("a2", "audio", 1.1, 0.4)])]
    OUT_OF_TWO = [("group", ["a0"]), ("duplicate", "G1"), ("group", ["G2"]), ("ungroup", "G2"), ("ungroup", "G3")]
    IN_BESIDE = [("group", ["i0", "v1"]), ("drag", "G1", 2, 3), ("alt_drag", "G1", -3, 0), ("in", "a2", "G2")]
    CLOSED_UP = [("group", ["v0", "v3"]), ("split", "G1", 6), ("group", ["G1", "G2"]), ("duplicate", "G3"), ("drag", "G4", 2, 3), ("delete", "G1", "ripple")]
    FINE = (
        ("two 聲像 one after the other: one is 左右平衡 now", PANNED, [("group", ["a0"]), ("drag", "G1", 1, 0), ("ungroup", "G1")], ()),
        ("a copy that came out into the group round it goes back to the clip's track", ROUND, OUT_OF_TWO, ()),
        ("two clips of one name: in and out is the same one", [("t0", "video", {"routes": [{"to": "b1"}]}, [("v0", "video", 0.0, 0.4)]),
                                                             ("t2", "audio", {}, [("a3", "audio", 0.0, 0.4)])],
         [("group", ["a3"]), ("group", ["v0"]), ("alt_drag", "G2", -1, 0), ("ungroup", "G3"), ("drag", "G2", -3, 3), ("in_and_out", "v0", "G2")], ()),
        ("a copy is held against itself, not against another that is soloed now", [("t0", "video", {}, [("v4", "video", 0.5, 0.4), ("v5", "video", 1.1, 0.9)]),
                                                                                  ("t1", "video", {}, []), ("t2", "audio", {"solo": True}, [("a0", "audio", 0.0, 0.9), ("a1", "audio", 1.1, 0.6)])],
         [("group", ["v5"]), ("ungroup", "G1"), ("group", ["v5", "a0"]), ("alt_drag", "G2", 1, 0), ("alt_drag", "G2", 1, 0), ("in", "a1", "G4")], ()),
        ("what the tracks of the copies do goes into the group with it", MUTED, IN_BESIDE, ()),
        ("a compound clip moved out of the part that was cut away: what is in it is heard", [("t0", "video", {}, [("v0", "video", 0.0, 0.6)])],
         [("group", ["v0"]), ("split", "G1", 2), ("compound", "G2"), ("group", ["G1", "G2"]), ("split", "G3", 5), ("delete", "G3"), ("out", "G1")], ()),
        ("波紋刪除 in a group closes up its copies, too", RIPPLE, CLOSED_UP, ()),
        ("a compound of pictures: its track in the group has its settings, and has them not", STILL,
         [("group", ["s4"]), ("compound", "G1"), ("group", ["G1"]), ("in_and_out", "a2", "G2")], ()),
        ("獨奏 goes along with the clips in another project too", ELSEWHERE, [("group", ["v3", "x1"]), ("other", "G1", "ungroup")], [("t1", "video", {"solo": True}, [])]),
        ("what the group's track did went into the group, and back", BESIDE, [("group", ["v3"]), ("in_and_out", "a5", "G1")], ()),
        ("the track it was taken off has its 獨奏 again", [("t0", "video", {**LESS, "solo": True}, [("s0", "shape", 0.0, 0.6)]), ("t1", "video", {}, [("v1", "video", 0.5, 0.6)])],
         [("group", ["s0"]), ("in_and_out", "v1", "G1")], ()),
        ("the track made for it is gone again", [("t0", "video", {}, [("v1", "video", 0.0, 0.4)]), ("t2", "video", {}, [("x3", "text", 0.0, 0.4)]),
                                               ("t3", "video", {"gain": 0.5}, [("i4", "image", 0.0, 0.9), ("i5", "image", 0.9, 0.4)])],
         [("group", ["i5"]), ("group", ["x3", "G1"]), ("in_and_out", "v1", "G1")], ()),
        ("the settings are on the outermost track they came from", [("t4", "audio", {"gain": 0.5}, [("a4", "audio", 0.0, 0.4)])],
         [("group", ["a4"]), ("group", ["a4"]), ("delete", "G2", "delete")], ()),
        ("a soloed group is deleted, and its track with it", [("t1", "audio", {"solo": True}, [("a0", "audio", 0.5, 0.4)]), ("t2", "audio", {}, [("a2", "audio", 1.0, 0.6)])],
         [("group", ["a0"]), ("new_track", "t1", "audio"), ("delete", "G1", "delete")], ()),
        ("a part that was cut away is there in the copy", [("t2", "audio", {}, [("a2", "audio", 0.0, 0.6), ("a3", "audio", 0.8, 0.4)])],
         [("group", ["a3", "a2"]), ("group", ["G1"]), ("split", "G2", 2), ("delete", "G3", "delete"), ("other", "G1", "delete")], [("t3", "video", {}, [])]),
        ("soloed with the clip moved in, on the track made for the group", [("t3", "video", {"solo": True}, [("v5", "video", 1.6, 0.4)]),
                                                                          ("t4", "video", LESS, [("v6", "video", 0.2, 0.4), ("v7", "video", 0.8, 0.4)])],
         [("group", ["v7"]), ("in", "v5", "G1")], ()))

    def test_what_is_fine(self):
        for what, scene, steps, other in self.FINE:
            with self.subTest(what):
                self.assertEqual(len(kit.play(scene, steps, other).steps), len(steps))

    COPIES = (
        ("the later one is where it was put in", [("t2", "audio", {}, [("a1", "audio", 0.0, 0.6), ("a2", "audio", 1.1, 0.4)])],
         [("group", ["a1"]), ("duplicate", "G1"), ("in_and_out", "a2", "G2")]),
        ("in the first one it is before 0", [("t0", "video", {}, [("v0", "video", 0.0, 0.6)]), ("t2", "video", {}, [("x4", "text", 0.2, 0.6)])],
         [("group", ["x4"]), ("alt_drag", "G1", -1, 0), ("drag", "G1", -1, 3), ("in_and_out", "v0", "G1")]),
        ("the first one shows another part", [("t1", "video", {}, [("v6", "video", 0.0, 0.4)]), ("t2", "video", {}, []), ("t4", "audio", {}, [("a3", "audio", 1.3, 0.9)])],
         [("group", ["v6"]), ("split", "G1", 2), ("drag", "G2", -1, 3), ("in", "a3", "G2"), ("out", "a3")]))

    @unittest.expectedFailure
    def test_out_of_a_copy(self):
        """KNOWN "out of a copy". An unexpected success: it is mended - take the name out of groupsoundkit.KNOWN and random_step() (and this
        mark away)."""
        wrong = []
        for what, scene, steps in self.COPIES:
            try:
                kit.play(scene, steps)
            except kit.Failed as exc:
                wrong.append(f"{what}: {exc}")
        self.assertEqual(wrong, [])

    def test_out_of_a_copy_is_not_done_at_random(self):
        """Only that: out of a group that is shown once it is."""
        for _, scene, steps in self.COPIES:
            self.assertTrue(kit.out_of_a_copy(kit.play(scene, steps[:-1]), steps[-1]), steps)
        for what, scene, steps, other in self.FINE:
            if steps[-1][0] == "in_and_out":
                self.assertFalse(kit.out_of_a_copy(kit.play(scene, steps[:-1], other), steps[-1]), what)
        self.assertIn("out of a copy", kit.KNOWN)

    APART = (
        ("a fader", [("t0", "video", {"gain": 0.5}, [("v0", "video", 0.2, 0.4)]), ("t3", "audio", {}, [("a2", "audio", 0.0, 0.6)])],
         [("group", ["v0"]), ("alt_drag", "G1", -2, 3), ("in", "a2", "G1")]),
        ("靜音", [("t1", "video", {}, [("v1", "video", 0.0, 0.9)]), ("t2", "audio", {}, [("a0", "audio", 0.0, 0.9)])],
         [("group", ["a0"]), ("set", "N1", "muted", True), ("alt_drag", "G1", 2, 3), ("in", "v1", "G1")]),
        ("the copy is outside of the group round it", [("t1", "video", {"muted": True}, [("x4", "text", 0.0, 0.4)]), ("t3", "audio", {}, [("a0", "audio", 0.0, 0.4)]),
                                                       ("t4", "audio", {}, [("a3", "audio", 0.9, 0.9)])],
         [("group", ["a3"]), ("group", ["x4", "G1"]), ("alt_drag", "G2", 1, 0), ("ungroup", "G2"), ("in", "a0", "G1")]))

    @unittest.expectedFailure
    def test_into_one_of_copies_apart(self):
        """KNOWN "copies apart". An unexpected success: take the name out of groupsoundkit.KNOWN and random_step() (and this mark away)."""
        wrong = []
        for what, scene, steps in self.APART:
            try:
                kit.play(scene, steps)
            except kit.Failed as exc:
                wrong.append(f"{what}: {exc}")
        self.assertEqual(wrong, [])

    def test_into_one_of_copies_apart_is_not_done_at_random(self):
        """Only that: into a group whose copy is on a track that does the same it is, and into the one that is on a track that does nothing."""
        for what, scene, steps in self.APART:
            self.assertTrue(kit.into_copies_apart(kit.play(scene, steps[:-1]), steps[-1]), what)
        scene = self.APART[0][1]
        for steps in ([("group", ["v0"]), ("in", "a2", "G1")], [("group", ["v0"]), ("duplicate", "G1"), ("in", "a2", "G1")],
                      [("group", ["v0"]), ("alt_drag", "G1", -2, 3), ("in", "a2", "G2")]):
            w = kit.play(scene, steps)
            self.assertEqual(len(w.steps), len(steps), steps)
            self.assertFalse(kit.into_copies_apart(kit.play(scene, steps[:-1]), steps[-1]), steps)
        self.assertIn("copies apart", kit.KNOWN)

    CHANGED = [("t0", "video", {"muted": True, **LESS}, [("s0", "shape", 0.5, 0.4), ("v1", "video", 0.9, 0.4)]), ("t2", "audio", {}, [("a3", "audio", 0.2, 0.9)])]
    MOVED_ON = [("group", ["a3"]), ("group", ["G1", "v1"]), ("group", ["s0"]), ("set", "N3", "muted", None), ("in", "v1", "G3"), ("delete", "G3", "track")]

    @unittest.expectedFailure
    def test_changed_in_a_group_and_moved_on(self):
        """KNOWN "changed in a group". An unexpected success: take the name out of groupsoundkit.KNOWN and random_step() (and this mark away)."""
        kit.play(self.CHANGED, self.MOVED_ON)

    def test_changed_in_a_group_and_moved_on_is_not_done_at_random(self):
        """Only that: not changed by hand, it is; and so is a clip that is on the level."""
        self.assertTrue(kit.changed_in_a_group(kit.play(self.CHANGED, self.MOVED_ON[:4]), self.MOVED_ON[4]))
        self.assertFalse(kit.changed_in_a_group(kit.play(self.CHANGED, self.MOVED_ON[:3]), self.MOVED_ON[4]))
        self.assertFalse(kit.changed_in_a_group(kit.play(self.CHANGED, self.MOVED_ON[2:3]), ("in", "v1", "G1")))
        w = kit.play(self.CHANGED, [s for s in self.MOVED_ON if s[0] != "set"])
        self.assertEqual(len(w.steps), len(self.MOVED_ON) - 1)
        self.assertIn("changed in a group", kit.KNOWN)

    def broken(self, name, spoil, scene, steps, other=()):
        """What the checks say when edit.<name> does spoil(its result, the project) as well."""
        real = getattr(edit, name)

        def also(root, level, *args, **kw):
            out = real(root, level, *args, **kw)
            spoil(root)
            return project.link(root) and out
        with mock.patch.object(edit, name, also), self.assertRaises(kit.Failed) as got:
            kit.play(scene, steps, other)
        return got.exception.kind()

    def test_what_is_not(self):
        inside = lambda p: next(c for t in p["tracks"] for c in t["clips"] if project.is_group(c))["tracks"]      # noqa: E731
        beside = lambda **on: lambda p: next(t for t in inside(p) if any(c["name"] == "v3" for c in t["clips"])).update(on)      # noqa: E731
        first = [("group", ["v3"])]
        self.assertEqual(self.broken("move_into_group", beside(gain=0.7), self.BESIDE, first + [("in", "a5", "G1")]), ("E", "in", "a clip's volume changed"))
        for on, why in (({"gain": 0.7}, "a clip's volume changed"), ({"hidden": True}, "another track's settings changed")):
            self.assertEqual(self.broken("move_out_of_group", beside(**on), self.BESIDE, first + [("in_and_out", "a5", "G1")]), ("E", "in_and_out", why))
        fine = [("group", ["v3", "x1"]), ("other", "G1", "ungroup")]
        for on, more in (({"solo": True, "gain": 0.5}, "gain"), ({"solo": True, "routes": [{"to": "b1"}]}, "routes")):
            self.assertEqual(self.broken("ungroup", lambda q, k=more: edit.track_by_id(q, "t1").pop(k), self.ELSEWHERE, fine, [("t1", "video", on, [])]),
                             ("E", "other", "a track of another project changed"))

    def test_what_is_not_beside_what_else_is_fine(self):
        """The same steps as in FINE, with a fault next to what is let through."""
        on = lambda p, tid: edit.track_by_id(p, tid)      # noqa: E731
        real = edit._balance
        with mock.patch.object(edit, "_balance", lambda pan: real(pan) | {"params": {"bal": 30.0}}), self.assertRaises(kit.Failed) as got:
            kit.play(self.PANNED, [("group", ["a0"]), ("drag", "G1", 1, 0), ("ungroup", "G1")])
        self.assertEqual(got.exception.kind(), ("A", "ungroup", "a clip's volume changed"))
        groups_ = lambda p: groups(p["tracks"])      # noqa: E731
        times = iter((False, True))                                # (the second time one is taken apart)
        self.assertEqual(self.broken("ungroup", lambda p: next(times) and on(p, "t1").update(pan=0.2), self.ROUND, self.OUT_OF_TWO),
                         ("A", "ungroup", "a clip's volume changed"))
        self.assertEqual(self.broken("move_into_group", lambda p: [ct.pop("muted", None) for g in groups_(p) for ct in g["tracks"]], self.MUTED, self.IN_BESIDE)[1:],
                         ("in", "a clip's volume changed"))
        self.assertEqual(self.broken("move_into_group", lambda p: on(p, "t2").update(gain=0.5), self.MUTED, self.IN_BESIDE), ("E", "in", "another track's settings changed"))
        self.assertEqual(self.broken("move_out_of_group", lambda p: [ct.update(hidden=True) for g in groups_(p) for ct in g["tracks"] if ct["clips"]], self.STILL,
                                     [("group", ["s4"]), ("compound", "G1"), ("group", ["G1"]), ("in_and_out", "a2", "G2")]), ("E", "in_and_out", "another track's settings changed"))
        gone = edit.ripple_delete
        with mock.patch.object(edit, "ripple_delete", lambda p, ids: (gone(p, ids), edit.find(p, "v2")[1].update(start_us=0))), self.assertRaises(kit.Failed) as got:
            kit.play(self.RIPPLE, self.CLOSED_UP)
        self.assertEqual(got.exception.kind(), ("E", "delete", "a clip is gone"))


class ReviewNotes(kit.Tones):
    """The review of PR #125 (S1_group_sound.md), F1 to F6: its steps and its numbers, by the mix."""

    def project(self, *tracks):
        """[(kind, what the track does, its clips (name, kind, start, seconds))]: tracks t0, t1 ... from the bottom up."""
        return kit.build([(f"t{i}", *t) for i, t in enumerate(tracks)])

    def loud(self, p, name, *times):
        """How loud clip `name` is, left, in the 0.1 s from each of these times on (none: 0.3)."""
        x = self.measured(project.link(p), 3.0)[name][:, 0]
        got = [round(float(x[int(round(t * 10))]), 2) for t in times or (0.3,)]
        return got if times else got[0]

    def on(self, p, tid):
        """What track tid does."""
        return {k: v for k, v in edit.track_by_id(p, tid).items() if k not in ("id", "kind", "name", "clips")}

    def near(self, got, want, msg=None):
        np.testing.assert_allclose(got, want, atol=0.02, err_msg=str(msg))

    def test_f1_a_pictures_track_does_nothing_to_the_sounds_it_is_grouped_with(self):
        for on, was in (({"muted": True}, 1.0), ({"gain": 0.5}, 1.0), ({"solo": True}, 0.0)):
            with self.subTest(on):
                p = self.project(("video", on, [("im", "image", 0, 1)]), ("audio", {}, [("a", "audio", 0, 1)]))
                heard = [self.loud(p, "a")]
                g = edit.make_group(p, p, ["im", "a"])
                heard.append(self.loud(p, "a"))
                edit.ungroup(p, p, g["id"])
                heard.append(self.loud(p, "a"))
                self.near(heard, [was] * 3, "before, grouped, ungrouped")
                self.assertEqual(self.on(p, "t1"), {})

    def test_f1_again_and_again_it_is_no_quieter(self):
        p = self.project(("video", {"gain": 0.8}, [("im", "image", 0, 1)]), ("audio", {}, [("a", "audio", 0, 1)]))
        heard = []
        for _ in range(5):
            edit.ungroup(p, p, edit.make_group(p, p, ["im", "a"])["id"])
            heard.append(self.loud(p, "a"))
        self.near(heard, [1.0] * 5)                      # (it was 0.8, 0.64, 0.51, 0.41, 0.33)

    def test_f1_deleted_the_sounds_track_is_as_it_was(self):
        p = self.project(("video", {"muted": True}, [("im", "image", 0, 1)]), ("audio", {}, [("a", "audio", 0, 1)]))
        edit.delete_many(p, [edit.make_group(p, p, ["im", "a"])["id"]])
        self.assertEqual(self.on(p, "t1"), {})

    def test_f1_a_sound_moved_into_a_group_of_pictures(self):
        p = self.project(("video", {"muted": True}, [("im", "image", 0, 1)]), ("audio", {}, [("a", "audio", 0, 1)]))
        g = edit.make_group(p, p, ["im"])
        edit.move_into_group(p, p, ["a"], g["id"])
        heard = [self.loud(p, "a")]
        edit.move_out_of_group(p, p, ["a"])
        self.near(heard + [self.loud(p, "a")], [1.0, 1.0], "in, out")

    def test_f2_moved_in_a_clip_does_not_go_through_the_tracks_setting(self):
        """The group has one sound, and is on its track: four ways to have more to do with that one."""
        def later(p):
            return edit.make_group(p, p, ["v"])

        def cut(p):
            g = edit.make_group(p, p, ["v"])
            edit.split(p, g["id"], S // 2)
            return g

        def nested(p):
            g = edit.make_group(p, p, ["v"])
            edit.make_group(p, p, [g["id"], "w"])
            return g

        def changed(p):
            g = edit.make_group(p, p, ["v"])
            g["tracks"][0]["gain"] = 0.9
            return g
        for how in (later, cut, nested, changed):
            for on in ({"gain": 0.5}, {"muted": True}):
                with self.subTest((how.__name__, on)):
                    p = self.project(("video", on, [("v", "video", 0, 1)] + ([("late", "video", 1.5, 0.5)] if how is later else [])),
                                     ("video", {}, [("w", "video", 0, 1)]), ("audio", {}, [("a", "audio", 0, 0.5)]))
                    g = how(p)
                    heard = [self.loud(p, "a")]
                    edit.move_into_group(p, p, ["a"], g["id"])
                    heard.append(self.loud(p, "a"))
                    edit.ungroup(p, p, g["id"])
                    heard.append(self.loud(p, "a"))
                    self.near(heard, [1.0] * 3, "before, in, ungrouped")

    def test_f3_moved_into_one_the_copy_on_another_track_is_as_loud_as_before(self):
        p = self.project(("video", {"gain": 0.5}, [("v", "video", 0, 1)]), ("video", {}, []), ("audio", {}, [("a", "audio", 0, 1)]))
        g = edit.make_group(p, p, ["v"])
        copy_ = edit.duplicate_clips(p, p, [g["id"]])[0]
        edit.move_many(p, [copy_["id"]], 0, -1)
        self.assertEqual([[c["id"] for c in t["clips"]] for t in p["tracks"]], [[g["id"]], [copy_["id"]], ["a"]])
        self.near(self.loud(p, "v", 0.5, 1.5), [0.5, 1.0])
        edit.move_into_group(p, p, ["a"], g["id"])
        self.near(self.loud(p, "v", 0.5, 1.5), [0.5, 1.0])

    def test_f4_however_it_is_deleted_the_track_has_its_settings_back(self):
        def outer(p, g):
            edit.delete_many(p, [edit.make_group(p, p, [g["id"], "w"])["id"]])

        def inner(p, g):
            h = edit.make_group(p, p, [g["id"], "w"])
            edit.delete_many(p, [g["id"]])
            edit.ungroup(p, p, h["id"])

        def sound_first(p, g):
            edit.delete_many(p, ["a"])
            edit.delete_many(p, [g["id"]])

        def sound_first_then_ungrouped(p, g):
            edit.delete_many(p, ["a"])
            edit.ungroup(p, p, g["id"])

        def compound(p, g):
            edit.set_canvas(p, g["compound_id"], True)
            edit.delete_many(p, [g["id"]])
        for how in (outer, inner, sound_first, sound_first_then_ungrouped, compound):
            with self.subTest(how.__name__):
                p = self.project(("video", {}, [("v", "video", 0, 1)]), ("video", {}, [("w", "video", 0, 1)]),
                                 ("audio", {"gain": 0.5}, [("a", "audio", 0, 1)]))
                how(p, edit.make_group(p, p, ["v", "a"]))
                self.assertEqual(self.on(p, "t2"), {"gain": 0.5})

    def test_f5_pasted_into_another_project_its_tracks_are_left_alone(self):
        p = self.project(("video", {}, [("v", "video", 0, 1)]), ("audio", {"gain": 0.5, "muted": True}, [("a", "audio", 0, 1)]))
        g = edit.make_group(p, p, ["v", "a"])
        held = edit.copy_clips(p, [g["id"]])
        for on in ({"solo": True}, {}):
            with self.subTest(on):
                q = self.project(("video", {}, [("w", "video", 0, 1)]), ("audio", on, []))
                new = edit.paste_clips(q, q, held, 3 * S // 2)[0]
                self.assertEqual((self.on(q, "t0"), self.on(q, "t1")), ({}, on), "pasted")
                edit.delete_many(q, [new["id"]])
                self.assertEqual((self.on(q, "t0"), self.on(q, "t1")), ({}, on), "deleted")

    def test_f5_a_new_track_is_not_the_one_deleted(self):
        p = self.project(("video", {}, [("v", "video", 0, 1)]), ("audio", {"gain": 0.5}, [("a", "audio", 0, 1)]))
        g = edit.make_group(p, p, ["v", "a"])
        edit.delete_track(p, "t1")
        new = edit.add_track(p, "audio")
        edit.delete_many(p, [g["id"]])
        self.assertNotIn("gain", new)

    def test_f6_moved_in_an_earlier_clip_the_keyframes_stay_where_they_are(self):
        for on, want in (({"gain": gs.keys((1, 0.2), (2, 1.0))}, [0.24, 0.48, 0.72, 0.96]), ({"muted": gs.keys((0, True), (1.5, False))}, [0, 0, 1, 1])):
            with self.subTest(on):
                p = self.project(("video", {}, [("v", "video", 1, 1)]), ("audio", on, [("a", "audio", 1, 1)]), ("audio", {}, [("e", "audio", 0, 1)]))
                g = edit.make_group(p, p, ["v", "a"])
                times = (1.0, 1.3, 1.6, 1.9)
                self.near(self.loud(p, "a", *times), want, "grouped")
                edit.move_into_group(p, p, ["e"], g["id"])
                self.near(self.loud(p, "a", *times), want, "moved in")
                edit.ungroup(p, p, g["id"])
                self.near(self.loud(p, "a", *times), want, "ungrouped")


if __name__ == "__main__":
    unittest.main()
