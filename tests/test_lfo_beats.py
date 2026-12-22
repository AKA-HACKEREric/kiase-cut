"""An LFO that keeps time with a sound clip (lfo.py's beat_of): every edit of the sound - its BPM, place, speed, trim - or of the clip
the LFO is on writes the beat it now has into the LFO; one whose sound is gone keeps the last."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, lfo, nodegraph, project, soundauto, soundedit  # noqa: E402
from test_driven_numbers import shape  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


class FollowTests(unittest.TestCase):
    def setUp(self):
        self.p = project.new(640, 360, 30)
        self.p["tracks"][:] = []
        shape(self.p, "c1", start=2 * S)
        self.p["tracks"].append({"id": "a", "kind": "audio", "name": "a", "clips": [
            {"id": "song", "type": "audio", "name": "song", "start_us": 0, "duration_us": 20 * S, "source_start_us": 0, "volume": 1.0,
             "media": {"path": "x.wav", "duration_us": 60 * S}, "beat": {"on": True, "bpm": 120.0, "offset_us": S // 4}}]})
        project.link(self.p)
        project.refresh_duration(self.p)
        self.h = edit.History(self.p)
        self.spec = lfo.make(unit="beat", rate=2.0, amp=0.2, beat_of="song")

    def do(self, fn, *a, **k):
        return self.h.do("x", fn, *a, **k)

    def clip(self, cid="c1"):
        return edit.find(self.p, cid)[1]

    def now(self, prop="transform.x", cid="c1"):
        x = self.clip(cid)["expr"][prop]
        return round(x["bpm"], 6), round(x["beat0"], 6), x["beat_of"]

    def on_clip(self):
        self.do(edit.set_prop_expr, "c1", "transform.x", self.spec)

    def test_taken_when_it_is_set(self):
        self.on_clip()
        self.assertEqual(self.now(), (120.0, -1.75, "song"))                    # (beat 0 at 0.25 s, the clip at 2 s)
        want = [b for b in edit.beats_for(self.p, [2 * S], ids=True)]
        self.assertEqual(want, [("song", 120.0, [-1.75], "song")])

    def test_the_sound_changes(self):
        self.on_clip()
        self.do(edit.set_beat, "song", bpm=90.0)
        self.assertEqual(self.now(), (90.0, -1.75, "song"))
        self.do(edit.set_beat, "song", offset_us=S // 2)
        self.assertEqual(self.now()[1], -1.5)
        self.do(edit.move, "song", S)
        self.assertEqual(self.now()[1], -0.5)
        self.do(edit.trim_start, "song", int(1.2 * S))                          # (the music stays where it is)
        self.assertEqual(self.now()[1], -0.5)
        self.do(edit.set_speed, "song", 2.0)
        self.assertEqual(self.now()[0], 180.0)
        for _ in range(5):
            self.h.undo()
        self.assertEqual(self.now(), (120.0, -1.75, "song"))                     # (each with its edit, in one step)

    def test_the_clip_moves(self):
        self.on_clip()
        self.do(edit.move, "c1", 5 * S)
        self.assertEqual(self.now()[1], -4.75)
        right = self.do(edit.split, "c1", 6 * S)
        self.assertEqual(self.now(cid=right["id"])[1], -5.75)

    def test_the_sound_is_gone(self):
        self.on_clip()
        self.do(edit.set_beat, "song", on=False)
        self.assertEqual(self.now(), (120.0, -1.75, "song"))                     # (switched off: as it was, and followed again when it is on)
        self.do(edit.set_beat, "song", on=True, bpm=100.0)
        self.assertEqual(self.now()[0], 100.0)
        self.do(edit.delete, "song")
        self.assertEqual(self.now(), (100.0, -1.75, ""))
        self.assertNotIn(edit.FOLLOWED_BEATS, self.p)                             # (no edit looks for one any more)
        self.h.undo()
        self.assertEqual(self.now()[2], "song")
        self.do(edit.set_beat, "song", bpm=60.0)
        self.assertEqual(self.now()[0], 60.0)

    def test_old_ones_do_not_change(self):
        self.do(edit.set_prop_expr, "c1", "transform.x", lfo.make(unit="beat", bpm=120.0, beat0=-1.75))
        self.do(edit.set_beat, "song", bpm=90.0)
        self.assertEqual(self.now(), (120.0, -1.75, ""))
        self.assertNotIn(edit.FOLLOWED_BEATS, self.p)

    def test_everywhere_an_lfo_can_be(self):
        r = self.do(edit.add_rack_param, "k", 0.0)
        self.do(edit.set_rack_lfo, r["id"], self.spec)
        self.do(soundedit.add_effect, ("clip", "song"), "gain")
        self.do(soundedit.add_effect, ("track", "a"), "gain")
        name = soundedit._spec(soundedit.chain(self.p, ("track", "a"))[0], next(iter(soundedit.chain(self.p, ("track", "a"))[0]["params"])))["name"]
        for target in (("clip", "song"), ("track", "a")):
            self.do(soundedit.set_expr, target, soundedit.chain(self.p, target)[0]["id"], name, self.spec)
        self.h.do("x", lambda root: soundauto.follow(root, root, ("track", "a", "pan"), self.spec))
        e = self.do(edit.add_effect, "c1", nodegraph.GRAPH if hasattr(nodegraph, "GRAPH") else "nodes:graph")
        nid = self.do(edit.add_graph_node, "c1", e["id"], {"type": nodegraph.LFO}, 0, 0)
        nid = nid if isinstance(nid, str) else nid["id"]
        self.do(edit.set_graph_lfo, "c1", e["id"], nid, self.spec)
        self.do(edit.set_beat, "song", bpm=77.0)

        def all_of(x):
            if isinstance(x, dict):
                if x.get("beat_of"):
                    yield x
                for v in x.values():
                    yield from all_of(v)
            elif isinstance(x, list):
                for v in x:
                    yield from all_of(v)
        found = list(all_of({"rack": self.p["rack"], "tracks": self.p["tracks"]}))
        self.assertEqual(len(found), 5)
        self.assertEqual({x["bpm"] for x in found}, {77.0})
        self.assertEqual(sorted(x["beat0"] for x in found), [-1.75, 0.25, 0.25, 0.25, 0.25])

    def test_a_clip_in_a_group_and_one_taken_into_a_compound(self):
        self.on_clip()
        self.h.do("x", lambda root: edit.make_group(root, root, ["c1"]))
        self.do(edit.set_beat, "song", bpm=95.0)
        inner = next(k for k in project.walk_clips(self.p["tracks"]) if k["id"] == "c1")
        self.assertEqual(inner["expr"]["transform.x"]["bpm"], 95.0)
        self.h.undo()
        self.h.undo()
        self.h.do("x", lambda root: edit.make_compound(root, root, ["c1"]))        # (the sound is not on its level any more)
        inner = next(k for comp in self.p["compounds"].values() for t in comp["tracks"] for k in t["clips"] if k["id"] == "c1")
        self.assertEqual((inner["expr"]["transform.x"]["bpm"], inner["expr"]["transform.x"]["beat_of"]), (120.0, ""))

    def test_kept_in_the_file(self):
        import json
        self.on_clip()
        back = project.normalize(json.loads(project.dumps(self.p)))
        h = edit.History(back)
        h.do("x", edit.set_beat, "song", bpm=80.0)
        self.assertEqual(edit.find(back, "c1")[1]["expr"]["transform.x"]["bpm"], 80.0)


class DialogTests(unittest.TestCase):
    def made(self, *specs, **k):
        from kiasecut.ui.lfodialog import LfoDialog
        return LfoDialog(None, "x", specs[0], "", True, list(specs), beats=lambda: [("song", 128.0, [0.5] * len(specs), "s1"),
                                                                                    ("beat", 90.0, [0.1] * len(specs), "s2")], **k)

    def test_pick_type_and_let_go(self):
        d = self.made(lfo.make(unit="beat"))
        self.assertEqual(d.specs()[0]["beat_of"], "")
        d._take(d.beats()[1])
        got = d.specs()[0]
        self.assertEqual((got["beat_of"], got["bpm"], got["beat0"]), ("s2", 90.0, 0.1))
        self.assertIn("beat", d.take.text())
        d.bpm.setValue(91.0)                                                     # (typed: the user's own)
        got = d.specs()[0]
        self.assertEqual((got["beat_of"], got["bpm"]), ("", 91.0))
        d._take(d.beats()[0])
        d._own_beat()
        self.assertEqual((d.specs()[0]["beat_of"], d.specs()[0]["bpm"]), ("", 128.0))

    def test_opened_on_one_that_follows(self):
        d = self.made(lfo.make(unit="beat", bpm=128.0, beat0=0.5, beat_of="s1"))
        self.assertIn("song", d.take.text())
        self.assertEqual(d.specs()[0]["beat_of"], "s1")
        gone = self.made(lfo.make(unit="beat", bpm=70.0, beat_of="zz"))
        self.assertNotIn("zz", gone.take.text())

    def test_several(self):
        a, b = lfo.make(unit="beat", beat_of="s1"), lfo.make(unit="beat")
        d = self.made(a, b)
        self.assertEqual([s["beat_of"] for s in d.specs()], ["s1", ""])          # (untouched: each its own)
        d._take(d.beats()[1])
        self.assertEqual([s["beat_of"] for s in d.specs()], ["s2", "s2"])

    def test_only_the_numbers_where_it_cannot_follow(self):
        d = self.made(lfo.make(unit="beat"), follows=False)
        d._take(d.beats()[0])
        self.assertEqual((d.specs()[0]["beat_of"], d.specs()[0]["bpm"]), ("", 128.0))


if __name__ == "__main__":
    unittest.main()
