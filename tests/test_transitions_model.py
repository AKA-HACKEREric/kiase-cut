"""轉場的資料模型 (kiasecut/transitions.py) and its edits (edit.add_transition ...): where an applied transition is kept, what
each edit does to it, undo / redo, save / load, the file's version numbers."""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import edit, project, transitions  # noqa: E402
from test_edit import clip, proj as plain_proj  # noqa: E402

S = 1_000_000
KEY, FLAG = transitions.KEY, transitions.FLAG


def video(cid, start, dur, src=0, length=10 * S, **kw):
    return clip(cid, start, dur, type="video", source_start_us=src, volume=1.0,
                media={"path": cid + ".mp4", "width": 1920, "height": 1080, "duration_us": length}, **kw)


def proj():
    """c1 | c2 | c3 meeting on one track (pictures: any length), a spare track, and two videos v1 | v2 with 1 s of
    material past each edge of the junction."""
    p = project.new()
    p["tracks"] = [
        {"id": "t0", "kind": "video", "name": "v", "clips": [clip("c1", 0, 4 * S), clip("c2", 4 * S, 4 * S), clip("c3", 8 * S, 4 * S)]},
        {"id": "t1", "kind": "video", "name": "v2", "clips": []},
        {"id": "t2", "kind": "video", "name": "v3", "clips": [video("v1", 0, 3 * S, src=0, length=4 * S),
                                                              video("v2", 3 * S, 3 * S, src=1 * S)]},
    ]
    project.refresh_duration(p)
    return project.link(p)


def history(p=None):
    p = p or proj()
    h = edit.History(p)
    kid = h.do("新增轉場", edit.new_transition)
    return p, h, kid


def tx(p, cid):
    return edit.find(p, cid)[1].get(KEY)


def span(p, cid):
    t, b = edit.find(p, cid)
    j = transitions.join_of(t, b)
    return (j.lo, j.hi) if j else None


class Compound(unittest.TestCase):
    def test_a_new_transition_is_a_component_compound_with_the_two_placeholders(self):
        p, _h, kid = history()
        comp = p["compounds"][kid]
        self.assertTrue(transitions.is_transition(comp))
        self.assertEqual((comp["kind"], comp["duration_us"], comp["component"]), ("transition", transitions.UNIT_US, True))
        slots = transitions.slots(comp)
        self.assertEqual(sorted(slots), ["a", "b"])
        self.assertEqual([t["clips"][0][transitions.SLOT] for t in comp["tracks"]], ["a", "b"])       # A under B
        for c in slots.values():                                # ordinary full-canvas layers: the compound draws as it is
            self.assertEqual((c["type"], c["start_us"], c["duration_us"]), ("image", 0, transitions.UNIT_US))
            self.assertEqual((c["asset"]["w"], c["asset"]["h"]), (comp["width"], comp["height"]))
        self.assertNotEqual(slots["a"]["id"], slots["b"]["id"])

    def test_it_is_left_out_of_the_compound_lists(self):
        p, _h, kid = history()
        self.assertIn(kid, project.group_compounds(p))
        self.assertNotIn(p["active_timeline"], project.group_compounds(p))

    def test_a_plain_compound_is_no_transition(self):
        p, h, _kid = history()
        with self.assertRaises(edit.EditError):
            h.do("轉場", edit.add_transition, "c2", p["active_timeline"])
        self.assertIsNone(tx(p, "c2"))


class Apply(unittest.TestCase):
    def test_apply_stores_a_reference_on_the_incoming_clip(self):
        p, h, kid = history()
        before = json.dumps(p["compounds"][kid], sort_keys=True, default=str)
        h.do("轉場", edit.add_transition, "c2", kid)
        self.assertEqual(tx(p, "c2"), {"id": kid, "duration_us": S, "align": "center", "params": {}, "sound": {"fade": "power"}})
        self.assertIsNone(tx(p, "c1"))
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))
        self.assertEqual(edit.find(p, "c2")[0][FLAG], 1)
        self.assertEqual(json.dumps(p["compounds"][kid], sort_keys=True, default=str), before)      # (not copied, not changed)
        # the clips themselves are where and as long as they were
        self.assertEqual([(c["start_us"], c["duration_us"]) for c in p["tracks"][0]["clips"]], [(0, 4 * S), (4 * S, 4 * S), (8 * S, 4 * S)])

    def test_undo_and_redo(self):
        p, h, kid = history()
        h.do("轉場", edit.add_transition, "c2", kid)
        h.undo()
        self.assertIsNone(tx(p, "c2"))
        self.assertNotIn(FLAG, p["tracks"][0])
        h.redo()
        self.assertEqual(tx(p, "c2")["id"], kid)
        self.assertEqual(p["tracks"][0][FLAG], 1)

    def test_no_junction_no_transition(self):
        p, h, kid = history()
        for cid in ("c1", "v1"):                                    # (nothing ends where they start)
            with self.assertRaises(edit.EditError):
                h.do("轉場", edit.add_transition, cid, kid)
        p2, h2, kid2 = history(plain_proj())
        with self.assertRaises(edit.EditError):                     # c2 starts at 5 s, c1 ends at 2 s: a gap
            h2.do("轉場", edit.add_transition, "c2", kid2)
        with self.assertRaises(edit.EditError):                     # a sound track
            h2.do("轉場", edit.add_transition, "c3", kid2)
        self.assertFalse(transitions.used(p2))

    def test_remove(self):
        p, h, kid = history()
        h.do("轉場", edit.add_transition, "c2", kid)
        h.do("移除轉場", edit.remove_transition, "c2")
        self.assertIsNone(tx(p, "c2"))
        self.assertNotIn(FLAG, p["tracks"][0])
        h.undo()
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))
        with self.assertRaises(edit.EditError):
            h.do("移除轉場", edit.remove_transition, "c3")

    def test_another_transition_takes_the_place_and_keeps_length_and_alignment(self):
        p, h, kid = history()
        other = h.do("新增轉場", edit.new_transition)
        h.do("轉場", edit.add_transition, "c2", kid, 2 * S, "end")
        h.do("轉場", edit.add_transition, "c2", other)
        self.assertEqual((tx(p, "c2")["id"], tx(p, "c2")["duration_us"], tx(p, "c2")["align"]), (other, 2 * S, "end"))
        self.assertEqual(p["tracks"][0][FLAG], 1)


class LengthAndAlignment(unittest.TestCase):
    def setUp(self):
        self.p, self.h, self.kid = history()
        self.h.do("轉場", edit.add_transition, "c2", self.kid)

    def test_length(self):
        p, h = self.p, self.h
        self.assertEqual(h.do("轉場長度", edit.set_transition_duration, "c2", 2 * S), 2 * S)
        self.assertEqual(span(p, "c2"), (3 * S, 5 * S))
        self.assertEqual(h.do("轉場長度", edit.set_transition_duration, "c2", 100 * S), 8 * S)      # (both clips whole)
        self.assertEqual(span(p, "c2"), (0, 8 * S))
        self.assertEqual(h.do("轉場長度", edit.set_transition_duration, "c2", 0), transitions.MIN_US)
        h.undo()
        h.undo()
        self.assertEqual(tx(p, "c2")["duration_us"], 2 * S)
        h.redo()
        self.assertEqual(tx(p, "c2")["duration_us"], 8 * S)

    def test_alignment(self):
        p, h = self.p, self.h
        h.do("轉場對齊", edit.set_transition_align, "c2", "end")
        self.assertEqual(span(p, "c2"), (3 * S, 4 * S))
        h.do("轉場對齊", edit.set_transition_align, "c2", "start")
        self.assertEqual(span(p, "c2"), (4 * S, 5 * S))
        h.do("轉場對齊", edit.set_transition_align, "c2", "center")
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))
        h.undo()
        self.assertEqual(tx(p, "c2")["align"], "start")
        with self.assertRaises(edit.EditError):
            h.do("轉場對齊", edit.set_transition_align, "c2", "middle")

    def test_alignment_cuts_the_length_to_the_clip_on_that_side(self):
        p, h = self.p, self.h
        h.do("轉場長度", edit.set_transition_duration, "c2", 8 * S)
        h.do("轉場對齊", edit.set_transition_align, "c2", "end")       # (all of it on c1: 4 s)
        self.assertEqual(span(p, "c2"), (0, 4 * S))

    def test_two_overlaps_on_one_clip_do_not_cross(self):
        p, h = self.p, self.h
        h.do("轉場長度", edit.set_transition_duration, "c2", 6 * S)      # 1 s - 7 s
        h.do("轉場", edit.add_transition, "c3", self.kid, 6 * S)         # would be 5 s - 11 s: starts where the first ends
        self.assertEqual(span(p, "c2"), (1 * S, 7 * S))
        self.assertEqual(span(p, "c3"), (7 * S, 9 * S))
        self.assertEqual(tx(p, "c3")["duration_us"], 2 * S)
        self.assertEqual(p["tracks"][0][FLAG], 2)

    def test_sound_setting_and_parameters(self):
        p, h, kid = self.p, self.h, self.kid
        h.do("轉場聲音", edit.set_transition_sound, "c2", "off")
        self.assertEqual(tx(p, "c2")["sound"], {"fade": "off"})
        with self.assertRaises(edit.EditError):
            h.do("轉場聲音", edit.set_transition_sound, "c2", "loud")
        p["compounds"][kid]["params"].append({"id": "p1", "name": "顏色", "kind": "color", "binds": []})
        h.do("轉場參數", edit.set_transition_param, "c2", "p1", "#ff0000")
        self.assertEqual(tx(p, "c2")["params"], {"p1": [1.0, 0.0, 0.0, 1.0]})
        with self.assertRaises(edit.EditError):                     # (never keyframed)
            h.do("轉場參數", edit.set_transition_param, "c2", "p1", {"keys": [[0, "#000000"], [S, "#ffffff"]]})
        h.do("轉場參數", edit.set_transition_param, "c2", "p1", None)
        self.assertEqual(tx(p, "c2")["params"], {})
        h.undo()
        self.assertEqual(tx(p, "c2")["params"], {"p1": [1.0, 0.0, 0.0, 1.0]})


class SpareMaterial(unittest.TestCase):
    def test_room_and_held_frames(self):
        p, h, kid = history()
        t = p["tracks"][2]
        v1, v2 = t["clips"]
        self.assertEqual(transitions.room(v1), (0.0, 1.0 * S))          # 4 s of source, 3 s used from 0
        self.assertEqual(transitions.room(v2), (1.0 * S, 6.0 * S))
        self.assertEqual(transitions.room(p["tracks"][0]["clips"][0]), (transitions.INF, transitions.INF))
        h.do("轉場", edit.add_transition, "v2", kid, 2 * S)               # 1 s each side: both have it
        self.assertEqual(transitions.held(transitions.join_of(t, v2)), (0, 0))
        h.do("轉場長度", edit.set_transition_duration, "v2", 3 * S)       # 1.5 s each side: half a second held on both
        self.assertEqual(transitions.held(transitions.join_of(t, v2)), (S // 2, S // 2))
        h.do("轉場對齊", edit.set_transition_align, "v2", "start")        # all of it after the junction: A needs 3 s, has 1
        self.assertEqual(transitions.held(transitions.join_of(t, v2)), (2 * S, 0))

    def test_speed_counts(self):
        p, _h, _kid = history()
        v2 = p["tracks"][2]["clips"][1]
        v2["speed"] = 2.0                                               # 1 s of source before it: half a second of clip
        self.assertEqual(transitions.room(v2), (0.5 * S, 1.5 * S))
        v2["freeze"] = {"on": True, "src_us": 2 * S}
        self.assertEqual(transitions.room(v2), (transitions.INF, transitions.INF))


class Rules(unittest.TestCase):
    """What Premiere does: it follows the pair, and goes when the two clips no longer meet."""

    def setUp(self):
        self.p, self.h, self.kid = history()
        self.h.do("轉場", edit.add_transition, "c2", self.kid)

    def gone(self):
        self.assertFalse(transitions.used(self.p))
        self.assertFalse(any(FLAG in t for t in project.all_tracks(self.p["tracks"])))

    def back(self):
        self.h.undo()
        self.assertEqual(span(self.p, "c2"), (3_500_000, 4_500_000))
        self.assertEqual(edit.find(self.p, "c2")[0][FLAG], 1)

    def test_moving_one_clip_away(self):
        self.h.do("移動", edit.move, "c2", 0, "t1")
        self.gone()
        self.back()
        self.h.do("移動", edit.move, "c1", 0, "t1")
        self.gone()
        self.back()

    def test_moving_both_together_follows(self):
        p, h = self.p, self.h
        h.do("移動", edit.move_many, ["c1", "c2"], 0, -1)          # one row up, together
        self.assertEqual(edit.find(p, "c2")[0]["id"], "t1")
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))
        self.assertEqual((p["tracks"][1][FLAG], FLAG in p["tracks"][0]), (1, False))
        h.do("移動", edit.move_many, ["c1", "c2"], 20 * S, 0)
        self.assertEqual(span(p, "c2"), (23_500_000, 24_500_000))

    def test_trimming_off_the_junction(self):
        self.h.do("修剪", edit.trim_end, "c1", 3 * S)
        self.gone()
        self.back()
        self.h.do("修剪", edit.trim_start, "c2", 5 * S)
        self.gone()
        self.back()

    def test_trimming_the_far_edges_keeps_it_and_shortens_it_when_the_clip_gets_too_short(self):
        p, h = self.p, self.h
        h.do("修剪", edit.trim_start, "c1", 2 * S)
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))
        h.do("修剪", edit.trim_start, "c1", 3_800_000)              # only 0.2 s of c1 left
        self.assertEqual(span(p, "c2"), (3_800_000, 4_200_000))
        self.assertEqual(tx(p, "c2")["duration_us"], 400_000)
        h.undo()
        self.assertEqual(tx(p, "c2")["duration_us"], S)

    def test_rolling_the_junction_follows(self):
        p, h = self.p, self.h

        def roll(level):
            edit.trim_end(level, "c1", 3 * S)
            edit.trim_start(level, "c2", 3 * S)
        h.do("修剪", roll)
        self.assertEqual(span(p, "c2"), (2_500_000, 3_500_000))

    def test_deleting_either_clip(self):
        self.h.do("刪除", edit.delete, "c1")
        self.gone()
        self.back()
        self.h.do("刪除", edit.delete, "c2")
        self.gone()
        self.back()

    def test_ripple_delete_puts_it_between_the_clips_now_meeting(self):
        p, h = self.p, self.h
        h.do("轉場", edit.add_transition, "c3", self.kid)
        h.do("波紋刪除", edit.ripple_delete, ["c2"])                # c1 | c3 now: c3's stays, c2's went with c2
        self.assertEqual(span(p, "c3"), (3_500_000, 4_500_000))
        self.assertEqual(p["tracks"][0][FLAG], 1)
        h.undo()
        self.assertEqual((span(p, "c2"), span(p, "c3")), ((3_500_000, 4_500_000), (7_500_000, 8_500_000)))

    def test_split(self):
        p, h = self.p, self.h
        right = h.do("分割", edit.split, "c2", 6 * S)
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))     # the left half keeps the one coming in
        self.assertIsNone(right.get(KEY))                           # the cut itself gets none
        self.assertEqual(p["tracks"][0][FLAG], 1)
        new_a = h.do("分割", edit.split, "c1", 2 * S)               # the outgoing clip split: its right half is now A
        j = transitions.join_of(p["tracks"][0], edit.find(p, "c2")[1])
        self.assertIs(j.a, edit.find(p, new_a["id"])[1])
        self.assertEqual((j.lo, j.hi), (3_500_000, 4_500_000))

    def test_copy_paste_and_duplicate_carry_it_with_the_pair(self):
        p, h, kid = self.p, self.h, self.kid
        payload = edit.copy_clips(p, ["c1", "c2"])
        new = h.do("貼上", lambda root: edit.paste_clips(root, root, payload, 20 * S))
        b = next(c for c in new if c["start_us"] == 24 * S)
        self.assertEqual(b[KEY]["id"], kid)
        self.assertEqual(span(p, b["id"]), (23_500_000, 24_500_000))
        alone = edit.copy_clips(p, ["c2"])                          # B alone, pasted where nothing ends: none
        got = h.do("貼上", lambda root: edit.paste_clips(root, root, alone, 40 * S))
        self.assertIsNone(got[0].get(KEY))
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))     # (the original keeps its own)

    def test_grouping_the_pair_and_ungrouping(self):
        p, h = self.p, self.h
        g = h.do("群組", lambda root: edit.make_group(root, root, ["c1", "c2"]))
        t, b = edit.find(p, "c2")
        self.assertEqual(t[FLAG], 1)
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))     # (in the group's own time)
        h.do("解散群組", lambda root: edit.ungroup(root, root, g["id"]))
        self.assertEqual(tx(p, "c2")["duration_us"], S)
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))
        h.undo()
        h.undo()
        self.assertEqual(edit.find(p, "c2")[0]["id"], "t0")
        self.assertEqual(span(p, "c2"), (3_500_000, 4_500_000))

    def test_grouping_one_of_the_pair_parts_them(self):
        self.h.do("群組", lambda root: edit.make_group(root, root, ["c2", "c3"]))
        self.gone()
        self.back()

    def test_making_a_compound_of_the_pair_takes_it_along(self):
        p, h = self.p, self.h
        c = h.do("複合片段", lambda root: edit.make_compound(root, root, ["c1", "c2"]))
        inner = c["compound"]["tracks"]
        b = next(k for t in inner for k in t["clips"] if k["id"] == "c2")
        self.assertEqual(b[KEY]["duration_us"], S)
        self.assertEqual([t.get(FLAG) for t in inner if t["clips"]], [1])

    def test_deleting_the_transition_compound(self):
        p, h, kid = self.p, self.h, self.kid
        h.do("刪除轉場", edit.delete_compound, kid)
        self.gone()
        h.undo()
        self.assertEqual(tx(p, "c2")["id"], kid)

    def test_a_clip_that_cannot_be_joined(self):
        p, h, kid = self.p, self.h, self.kid

        def matte(level):
            edit.find(level, "c1")[1]["matte_only"] = True
        h.do("只當遮罩", matte)
        self.gone()


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(dir="/mnt/data" if os.path.isdir("/mnt/data") else None)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "片.kiasecut.json")

    def read(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_save_and_load(self):
        p, h, kid = history()
        h.do("轉場", edit.add_transition, "c2", kid, 2 * S, "start")
        h.do("轉場", edit.add_transition, "v2", kid)
        project.save(p, self.path)
        d = self.read()
        self.assertEqual((d["version"], d["min_reader"]), (project.VERSION, project.TRANSITION_READER))
        q = project.load(self.path, keep_original=False)
        self.assertEqual(tx(q, "c2"), tx(p, "c2"))
        self.assertEqual(span(q, "c2"), (4 * S, 6 * S))
        self.assertEqual(span(q, "v2"), (2_500_000, 3_500_000))
        self.assertEqual([t.get(FLAG) for t in q["tracks"]], [1, None, 1])
        self.assertTrue(transitions.is_transition(q["compounds"][kid]))
        self.assertEqual(json.loads(project.dumps(q))["compounds"][kid], json.loads(project.dumps(p))["compounds"][kid])
        self.assertEqual(tx(q, "v2"), tx(p, "v2"))

    def test_the_track_count_in_a_file_is_not_trusted(self):
        p, h, kid = history()
        h.do("轉場", edit.add_transition, "c2", kid)
        project.save(p, self.path)
        d = self.read()
        tl = d["compounds"][d["active_timeline"]]
        tl["tracks"][0][FLAG] = 7
        tl["tracks"][1][FLAG] = 3
        tl["tracks"][2]["clips"][0][KEY] = {"id": kid, "duration_us": S}       # (no clip ends where v1 starts)
        tl["tracks"][2]["clips"][1][KEY] = {"id": "nothing", "duration_us": S}  # (no such transition)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        q = project.load(self.path, keep_original=False)
        self.assertEqual([t.get(FLAG) for t in q["tracks"]], [1, None, None])
        self.assertEqual([KEY in c for c in q["tracks"][2]["clips"]], [False, False])

    def test_a_project_without_transitions_needs_no_newer_reader(self):
        p = proj()
        project.save(p, self.path)
        d = self.read()
        self.assertEqual((d["version"], d["min_reader"]), (project.VERSION, project.MIN_READER))
        self.assertLess(project.MIN_READER, project.TRANSITION_READER)
        self.assertEqual(project.MIN_READER, 11)                      # what 0.5.0b1 reads
        self.assertNotIn(KEY, json.dumps(d))
        # with a transition put on and taken off again it is as it was
        _p, h, kid = history(p)
        h.do("轉場", edit.add_transition, "c2", kid)
        h.do("移除轉場", edit.remove_transition, "c2")
        project.save(p, self.path)
        self.assertEqual(self.read()["min_reader"], project.MIN_READER)

    def test_an_old_project_comes_back_as_it_was(self):
        """A file of the version before (11, no transitions): loaded and saved again it is the same but for the version
        number - and that a file's turn is written down now (upright.py) - and loading it changes nothing in what is stored."""
        p = plain_proj()
        project.save(p, self.path)
        d = self.read()
        d["version"] = 11
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        before = copy.deepcopy(self.read())
        q = project.load(self.path, keep_original=False)
        self.assertFalse(transitions.settle(q))                        # nothing for it to do
        other = os.path.join(self.dir, "又.kiasecut.json")
        project.save(q, other)
        with open(other, encoding="utf-8") as fh:
            after = json.load(fh)
        self.assertEqual(after["version"], project.VERSION)
        for c in project.all_clips(after):
            (c.get("media") or {}).pop("turn", None)
        self.assertEqual({k: v for k, v in after.items() if k != "version"}, {k: v for k, v in before.items() if k != "version"})
        again = os.path.join(self.dir, "再.kiasecut.json")            # and byte for byte the same file when saved again
        project.save(project.load(other, keep_original=False), again)
        with open(other, "rb") as a, open(again, "rb") as b:
            self.assertEqual(a.read(), b.read())


class Settle(unittest.TestCase):
    def test_a_plain_project_is_left_alone(self):
        p = plain_proj()
        before = project.dumps(p)
        self.assertFalse(transitions.settle(p))
        self.assertEqual(project.dumps(p), before)
        h = edit.History(p)
        h.do("移動", edit.move, "c1", 3 * S)
        self.assertNotIn(FLAG, project.dumps(p))
        self.assertNotIn('"' + KEY + '"', project.dumps(p))

    def test_joins_are_worked_out_from_the_clips_as_they_are(self):
        """What the renderer is given while a clip is being dragged (not yet an edit): the transition does not hold."""
        p, h, kid = history()
        h.do("轉場", edit.add_transition, "c2", kid)
        t = copy.deepcopy(project.detached(p)["compounds"][p["active_timeline"]]["tracks"][0])
        self.assertEqual(transitions.overlaps(t), [(3_500_000, 4_500_000)])
        t["clips"][1]["start_us"] += S
        self.assertEqual(transitions.overlaps(t), [])
        self.assertIs(transitions.sounding(t), t["clips"])


if __name__ == "__main__":
    unittest.main()
