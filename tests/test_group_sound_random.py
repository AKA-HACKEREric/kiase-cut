"""Random scenes put in groups, taken apart, moved in and out and deleted, by the mix that comes out: without 獨奏 a group taken apart
leaves the sound and the tracks as they were; a track in a group never has 獨奏 or a bus; and with every 獨奏 and 靜音 there is to be seen
off - the tracks', and 取消群組裡的靜音 of the groups - every clip is heard."""
import copy
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import test_group_sound as gs  # noqa: E402
import test_soundgraph as sg  # noqa: E402
from kiasecut import edit, project  # noqa: E402

S = gs.S
BUS = [{"id": "b1", "name": "B", "gain": 0.25}]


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


if __name__ == "__main__":
    unittest.main()
