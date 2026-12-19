"""clipstore.py: a project's state clip by clip - the undo history's snapshots and the renderer's copy share what did not change."""
import json
import os
import pickle
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut import clipstore, edit, framecache, project  # noqa: E402

S = 1_000_000


def clip(cid, start, dur, **kw):
    c = {"id": cid, "type": "image", "name": cid, "start_us": start, "duration_us": dur,
         "source_start_us": 0, "media": {"path": "x.png", "width": 1920, "height": 1080},
         "transform": {"x": 0.0, "y": {"keys": [[0, 0.0, 0, 0, 0, 0], [S, 1.0, 0, 0, 0, 0]]}, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    c.update(kw)
    return c


def proj():
    p = project.new()
    p["tracks"] = [
        {"id": "t0", "kind": "video", "name": "v", "clips": [clip("c1", 0, 2 * S), clip("c2", 5 * S, 2 * S), clip("c3", 8 * S, S)]},
        {"id": "t1", "kind": "video", "name": "v2", "clips": [clip("c4", 0, S)]},
    ]
    p["library"] = {"items": [{"id": "m1", "path": "x.png", "kind": "image", "name": "x.png"}], "folders": []}
    project.refresh_duration(p)
    project.link(p)
    edit.make_compound(p, p, ["c2", "c3"])            # (a compound clip in t0, its content shared)
    return project.link(p)


def blobs(state):
    return [b for _meta, tracks in state.comps.values() for _tm, clips in tracks for b in clips]


class StateTests(unittest.TestCase):
    def test_two_looks_at_the_same_project_are_equal_and_share_every_piece(self):
        p = proj()
        h = edit.History(p)
        a, b = h.snap(), h.snap()
        self.assertEqual(a, b)
        self.assertFalse(a != b)
        self.assertTrue(all(x is y for x, y in zip(blobs(a), blobs(b))))
        self.assertIs(a.top, b.top)

    def test_an_edit_changes_only_its_clip(self):
        p = proj()
        h = edit.History(p)
        a = h.snap()
        h.do("x", edit.set_transform, "c1", "x", 0.5)
        b = h.snap()
        self.assertNotEqual(a, b)
        changed = [(x, y) for x, y in zip(blobs(a), blobs(b)) if x is not y]
        self.assertEqual(len(changed), 1)
        self.assertEqual(clipstore.load(changed[0][1])["transform"]["x"], 0.5)

    def test_the_state_is_what_the_project_stores(self):
        p = proj()
        h = edit.History(p)
        data = h.snap().data()
        want = json.loads(project.dumps(p))
        for k in edit.History.SIDE:
            want.pop(k, None)
        self.assertEqual(data, want)
        self.assertEqual(json.loads(h.snap().text()), want)

    def test_equal_content_in_other_objects_is_equal(self):
        p = proj()
        a = edit.History(p).snap()
        b = edit.History(pickle.loads(pickle.dumps(p))).snap()       # (other strings, other dicts)
        self.assertEqual(a, b)

    def test_what_marshal_does_not_take_is_kept_as_json_took_it(self):
        class Number(float):
            pass
        p = proj()
        edit.find(p, "c1")[1]["transform"]["x"] = Number(0.25)
        h = edit.History(p)
        state = h.snap()
        self.assertEqual(state, h.snap())
        self.assertEqual(state.data()["compounds"][p["active_timeline"]]["tracks"][0]["clips"][0]["transform"]["x"], 0.25)


class HistoryTests(unittest.TestCase):
    def test_undo_and_redo_give_the_states_back(self):
        p = proj()
        h = edit.History(p)
        s0 = h.snap()
        h.do("a", edit.set_transform, "c1", "x", 0.5)
        s1 = h.snap()
        h.do("b", edit.rename_clip, "c4", "other")
        s2 = h.snap()
        self.assertEqual(h.undo(), "b")
        self.assertEqual(h.snap(), s1)
        self.assertEqual(h.undo(), "a")
        self.assertEqual(h.snap(), s0)
        self.assertEqual(h.redo(), "a")
        self.assertEqual(h.redo(), "b")
        self.assertEqual(h.snap(), s2)
        self.assertEqual(edit.find(p, "c4")[1]["name"], "other")

    def test_undo_keeps_the_clips_that_did_not_change(self):
        p = proj()
        h = edit.History(p)
        c1, c4 = edit.find(p, "c1")[1], edit.find(p, "c4")[1]
        h.do("a", edit.set_transform, "c1", "x", 0.5)
        h.undo()
        self.assertIs(edit.find(p, "c4")[1], c4)                     # (not read again)
        self.assertIsNot(edit.find(p, "c1")[1], c1)
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.0)
        comp = next(c for c in p["tracks"][0]["clips"] if c.get("compound_id"))
        self.assertIs(comp["compound"], p["compounds"][comp["compound_id"]])     # (linked to the compounds as they are now)

    def test_an_edit_that_fails_leaves_the_project_as_it_was(self):
        p = proj()
        h = edit.History(p)
        before = h.snap()

        def bad(root):
            edit.find(root, "c1")[1]["transform"]["x"] = 9.0
            raise edit.EditError("no")
        with self.assertRaises(edit.EditError):
            h.do("bad", bad)
        self.assertEqual(h.snap(), before)
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.0)
        self.assertEqual(h.undo_stack, [])

    def test_a_drag_is_one_step_back_to_where_it_began(self):
        p = proj()
        h = edit.History(p)
        start = h.snap()
        for i in range(1, 5):
            h.do("drag", edit.set_transform, "c1", "x", i / 10, merge="drag:1")
            h.now(known=True)                                        # (the preview's look between two ticks)
        self.assertEqual(len(h.undo_stack), 1)
        h.undo()
        self.assertEqual(h.snap(), start)

    def test_a_vouched_edit_reads_only_what_is_new(self):
        p = proj()
        h = edit.History(p)
        h.snap()
        read = []
        real = clipstore.blob
        clipstore.blob = lambda obj: (read.append(obj.get("id")), real(obj))[1]
        try:
            h.vouched = True
            h.do("a", edit.set_transform, "c1", "x", 0.5)
            self.assertEqual([i for i in read if i in ("c1", "c2", "c3", "c4")], [])      # (no clip read: none was new)
            self.assertFalse(h.vouched)
            after = h.snap()
            h.vouched = True                                      # (said, but an edit was made since: every clip is read)
            del read[:]
            h.private_copy()
            h.do("b", edit.split, "c4", S // 2)
            h.snap()
        finally:
            clipstore.blob = real
        h.undo()
        self.assertEqual(h.snap(), after)
        h.undo()
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.0)

    def test_a_vouched_edit_sees_a_clip_added_or_moved_since(self):
        p = proj()
        h = edit.History(p)
        h.snap()
        extra = clip("c9", 3 * S, S)
        p["tracks"][1]["clips"].append(extra)                     # (not through the history)
        moved = p["tracks"][0]["clips"].pop(0)
        p["tracks"][1]["clips"].append(moved)
        h.vouched = True
        h.do("a", edit.rename_clip, "c4", "x")
        h.undo()
        self.assertEqual([c["id"] for c in p["tracks"][1]["clips"]], ["c4", "c9", moved["id"]])
        self.assertEqual(edit.find(p, "c4")[1]["name"], "c4")

    def test_rewrite_changes_every_snapshot_as_text(self):
        p = proj()
        h = edit.History(p)
        h.do("a", edit.set_transform, "c1", "x", 0.5)
        h.do("b", edit.set_transform, "c1", "x", 0.7)
        h.undo()
        h.rewrite(lambda text: text.replace('"x.png"', '"y.png"'))
        h.undo()
        self.assertEqual(edit.find(p, "c1")[1]["media"]["path"], "y.png")
        h.redo()
        h.redo()
        self.assertEqual(edit.find(p, "c1")[1]["media"]["path"], "y.png")
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.7)

    def test_a_snapshot_as_json_text_is_still_taken(self):
        p = proj()
        h = edit.History(p)
        text = json.dumps({k: v for k, v in project.detached(p).items() if k not in h.SIDE})
        h.do("a", edit.set_transform, "c1", "x", 0.5)
        h._restore(text)
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.0)


class PrivateCopyTests(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        self.h = edit.History(self.p)

    def test_the_copy_is_the_project_as_a_pickle_copies_it(self):
        copy = self.h.private_copy()
        self.assertEqual(copy, pickle.loads(pickle.dumps(self.p)))
        self.assertIsNot(copy["library"], self.p["library"])

    def test_a_clip_that_did_not_change_is_the_same_object_in_the_next_copy(self):
        a = self.h.private_copy()
        self.h.do("a", edit.set_transform, "c1", "x", 0.5)
        b = self.h.private_copy()
        self.assertIs(edit.find(a, "c4")[1], edit.find(b, "c4")[1])
        self.assertIsNot(edit.find(a, "c1")[1], edit.find(b, "c1")[1])
        self.assertEqual(edit.find(a, "c1")[1]["transform"]["x"], 0.0)          # (the copy handed out before is as it was)
        self.assertEqual(edit.find(b, "c1")[1]["transform"]["x"], 0.5)
        self.assertIsNot(edit.find(a, "c4")[1], edit.find(self.p, "c4")[1])
        self.assertEqual(self.h.store.check_copies(), [])

    def test_a_clip_the_caller_writes_into_is_its_own(self):
        a = self.h.private_copy()
        b = self.h.private_copy(known=True, own={"c4"})
        self.assertIsNot(edit.find(a, "c4")[1], edit.find(b, "c4")[1])
        edit.find(b, "c4")[1]["transform"]["x"] = 0.9
        c = self.h.private_copy(known=True)
        self.assertEqual(edit.find(c, "c4")[1]["transform"]["x"], 0.0)
        self.assertEqual(self.h.store.check_copies(), [])

    def test_a_compound_clip_points_at_its_own_copy_s_compound(self):
        a = self.h.private_copy()
        b = self.h.private_copy(known=True)
        ca = next(c for c in a["tracks"][0]["clips"] if c.get("compound_id"))
        cb = next(c for c in b["tracks"][0]["clips"] if c.get("compound_id"))
        self.assertIsNot(ca, cb)
        self.assertIs(ca["compound"], a["compounds"][ca["compound_id"]])
        self.assertIs(cb["compound"], b["compounds"][cb["compound_id"]])
        self.assertIs(ca["transform"], cb["transform"])               # (what it holds itself is shared)

    def test_clips_that_are_written_into_later_are_read_afresh(self):
        self.assertEqual(clipstore.sharing(clip("a", 0, S)), clipstore.SHARED)
        self.assertEqual(clipstore.sharing(clip("a", 0, S, compound_id="k1", type="compound")), clipstore.SHALLOW)
        self.assertEqual(clipstore.sharing(clip("a", 0, S, parent="b")), clipstore.OWN)
        self.assertEqual(clipstore.sharing(clip("a", 0, S, effects=[{"id": "e", "graph": {"nodes": {}}}])), clipstore.OWN)
        self.assertEqual(clipstore.sharing(clip("a", 0, S, effects=[{"id": "e", "filter": "builtin:blur"}])), clipstore.SHARED)
        follower = clip("a", 0, S)
        follower["transform"]["path_id"] = "b"
        self.assertEqual(clipstore.sharing(follower), clipstore.OWN)


class SignatureTests(unittest.TestCase):
    """framecache.signatures: the same for a shared copy and for a pickled one, changed by a change inside a compound."""

    def test_the_same_signatures_for_both_kinds_of_copy(self):
        p = proj()
        h = edit.History(p)
        self.assertEqual(framecache.signatures(h.private_copy()), framecache.signatures(pickle.loads(pickle.dumps(p))))
        self.assertEqual(framecache.signatures(dict(h.private_copy(known=True), shared_copy=True)),
                         framecache.signatures(dict(h.private_copy(known=True), shared_copy=True)))

    def test_a_project_edited_in_place_is_read_again(self):
        p = proj()
        _w, before, _o, _t = framecache.signatures(p)
        edit.find(p, "c1")[1]["transform"]["x"] = 0.4               # (the same objects, other content)
        _w, after, _o, _t = framecache.signatures(p)
        self.assertNotEqual(before["c1"], after["c1"])
        self.assertEqual(before["c4"], after["c4"])

    def test_a_change_inside_a_compound_changes_the_clip_that_shows_it(self):
        p = proj()
        h = edit.History(p)
        comp = next(c for c in p["tracks"][0]["clips"] if c.get("compound_id"))
        _w, before, _o, _t = framecache.signatures(dict(h.private_copy(), shared_copy=True))
        inner = comp["compound"]["tracks"][0]["clips"][0]
        h.do("a", lambda root: inner["transform"].update(x=0.3))
        _w, after, _o, _t = framecache.signatures(dict(h.private_copy(), shared_copy=True))
        self.assertNotEqual(before[comp["id"]], after[comp["id"]])
        self.assertEqual(before["c1"], after["c1"])
        self.assertEqual(before["c4"], after["c4"])

    def test_a_change_of_one_keyframe_changes_its_clip(self):
        p = proj()
        h = edit.History(p)
        _w, before, _o, _t = framecache.signatures(dict(h.private_copy(), shared_copy=True))
        h.do("a", lambda root: edit.find(root, "c4")[1]["transform"]["y"]["keys"][1].__setitem__(1, 0.5))
        _w, after, _o, _t = framecache.signatures(dict(h.private_copy(), shared_copy=True))
        self.assertNotEqual(before["c4"], after["c4"])
        self.assertEqual(before["c1"], after["c1"])


if __name__ == "__main__":
    unittest.main()
