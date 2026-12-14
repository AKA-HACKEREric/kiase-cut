"""轉場 by laying one clip over another (Shift + drag: edit.overlap_move): the moved clip gives up the part that lies on the
other, a cross-fade goes on the junction on the side of the clip that stayed, marked live - both clips run on through
the overlap as they are (keyframes too), not held on their last / first frame."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import curves, edit, transitions  # noqa: E402
from test_transitions_model import KEY, S, proj, span, tx, video  # noqa: E402


def history():
    p = proj()
    return p, edit.History(p)


def clip_of(p, cid):
    return edit.find(p, cid)[1]


class Overlap(unittest.TestCase):
    def test_laying_the_later_clip_over_the_earlier_one_cuts_its_head(self):
        p, h = history()
        h.do("疊", edit.overlap_move, "c2", 3 * S, "t0")          # c2 (4 s at 4 s) dragged 1 s left, onto c1's tail
        c2 = clip_of(p, "c2")
        self.assertEqual((c2["start_us"], c2["duration_us"]), (4 * S, 3 * S))
        x = tx(p, "c2")
        self.assertEqual((x["id"], x["duration_us"], x["align"], x["live"]), ("tx_fade", S, "end", True))
        self.assertEqual(span(p, "c2"), (3 * S, 4 * S))

    def test_laying_the_earlier_clip_over_the_later_one_cuts_its_tail(self):
        p, h = history()
        t = edit.track_by_id(p, "t0")
        t["clips"] = [c for c in t["clips"] if c["id"] != "c1"]
        h.do("疊", edit.overlap_move, "c2", 4 * S + S // 2, "t0")   # c2 dragged 0.5 s right, onto c3's head
        c2 = clip_of(p, "c2")
        self.assertEqual((c2["start_us"], c2["duration_us"]), (4 * S + S // 2, 3 * S + S // 2))
        x = tx(p, "c3")
        self.assertEqual((x["duration_us"], x["align"], x["live"]), (S // 2, "start", True))
        self.assertEqual(span(p, "c3"), (8 * S, 8 * S + S // 2))

    def test_a_video_keeps_its_frames_where_they_were(self):
        p, h = history()
        v2 = clip_of(p, "v2")
        src0 = v2["source_start_us"]
        h.do("疊", edit.overlap_move, "v2", 2 * S + S // 2, "t2")    # 0.5 s over v1's tail
        v2 = clip_of(p, "v2")
        self.assertEqual(v2["start_us"], 3 * S)
        self.assertEqual(v2["source_start_us"], src0 + S // 2)
        j = transitions.join_of(edit.track_by_id(p, "t2"), v2)
        shown = transitions.incoming(v2, 2 * S + S // 2, 30, live=True)
        self.assertEqual(shown["start_us"], 2 * S + S // 2)
        self.assertEqual(shown["source_start_us"], src0)                  # the frame it showed there before the move
        self.assertEqual((j.lo, j.hi), (2 * S + S // 2, 3 * S))

    def test_keyframes_run_on_through_a_live_overlap(self):
        p, h = history()
        c2 = clip_of(p, "c2")
        c2["transform"] = dict(c2.get("transform") or {}, opacity={"keys": [[0, 0.0, 0, 0, 0, 0], [2 * S, 1.0, 0, 0, 0, 0]]})
        h.do("疊", edit.overlap_move, "c2", 3 * S, "t0")
        c2 = clip_of(p, "c2")
        shown = transitions.incoming(c2, 3 * S + S // 2, 30, live=True)          # 0.5 s into what was its head
        op = curves.value(shown["transform"]["opacity"], 3 * S + S // 2 - shown["start_us"])
        self.assertAlmostEqual(op, 0.25, places=3)
        held = transitions.incoming(c2, 3 * S + S // 2, 30)                      # (not live: as on its first frame)
        self.assertEqual(held["start_us"], 3 * S + S // 2)

    def test_the_outgoing_clip_runs_on_past_its_end(self):
        p, h = history()
        h.do("疊", edit.overlap_move, "c2", 3 * S, "t0")
        c1 = clip_of(p, "c1")
        shown = transitions.outgoing(c1, 4 * S + S // 2, 30, live=True)
        self.assertEqual(shown["start_us"], c1["start_us"])
        self.assertGreater(shown["start_us"] + shown["duration_us"], 4 * S + S // 2)

    def test_it_must_lie_on_one_clips_head_or_tail(self):
        p, h = history()
        with self.assertRaises(edit.EditError):
            h.do("疊", edit.overlap_move, "c2", 0, "t0")                    # over all of c1
        with self.assertRaises(edit.EditError):
            h.do("疊", edit.overlap_move, "c2", 4 * S, "t1")                # onto an empty track: nothing under it
        self.assertEqual(clip_of(p, "c2")["start_us"], 4 * S)               # (left as it was)
        self.assertNotIn(KEY, clip_of(p, "c2"))

    def test_another_transition_in_its_place_is_still_laid_over(self):
        p, h = history()
        h.do("疊", edit.overlap_move, "c2", 3 * S, "t0")
        h.do("換", edit.add_transition, "c2", transitions.BUILTIN + "push_left")
        x = tx(p, "c2")
        self.assertEqual((x["id"], x["duration_us"], x["align"], x["live"]), ("tx_push_left", S, "end", True))

    def test_undo_brings_back_the_head(self):
        p, h = history()
        h.do("疊", edit.overlap_move, "c2", 3 * S, "t0")
        h.undo()
        c2 = clip_of(h.proj, "c2")
        self.assertEqual((c2["start_us"], c2["duration_us"]), (4 * S, 4 * S))
        self.assertNotIn(KEY, c2)


class TimelineSpan(unittest.TestCase):
    def test_where_a_shift_drag_would_lie(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from kiasecut.ui.timeline import Timeline
        p = proj()
        t = edit.track_by_id(p, "t0")
        c2 = clip_of(p, "c2")
        self.assertEqual(Timeline._overlap_span(c2, t, 3 * S, 7 * S), (3 * S, 4 * S))
        self.assertIsNone(Timeline._overlap_span(c2, t, 0, 4 * S))           # all of c1
        self.assertIsNone(Timeline._overlap_span(c2, t, 3 * S + 1, 9 * S))    # (with c3 too: more than one)


if __name__ == "__main__":
    unittest.main()


class Summon(unittest.TestCase):
    def test_a_deleted_placeholder_comes_back_in_its_place(self):
        p, h = history()
        kid = h.do("新增轉場", edit.new_transition)
        comp = p["compounds"][kid]
        with self.assertRaises(edit.EditError):
            edit.restore_slot(comp, "a")                                  # (it is still there)
        for w in ("a", "b"):
            sid = transitions.slots(comp)[w]["id"]
            for t in comp["tracks"]:
                t["clips"] = [c for c in t["clips"] if c["id"] != sid]
        comp["tracks"].append({"id": "x", "kind": "video", "name": "x", "clips": []})
        a = edit.restore_slot(comp, "a")
        b = edit.restore_slot(comp, "b")
        self.assertEqual(sorted(transitions.slots(comp)), ["a", "b"])
        self.assertIs(comp["tracks"][0]["clips"][0], a)                     # A under everything
        self.assertIs(comp["tracks"][-1]["clips"][0], b)                    # B over everything
        self.assertEqual((a["start_us"], a["duration_us"]), (0, transitions.UNIT_US))
        self.assertEqual(len({t["id"] for t in comp["tracks"]}), len(comp["tracks"]))
        with self.assertRaises(edit.EditError):
            edit.restore_slot(p, "a")                                       # (not a transition)


class Fixed(unittest.TestCase):
    """固定長度: a section of a transition keeps its length (as in a one-second transition) whatever the overlap's."""
    U = transitions.UNIT_US

    def comp(self, *parts):
        c = transitions.blank("t", edit.new_clip_id)
        for a, b in parts:
            edit.set_transition_fixed(c, a, b)
        return c

    def test_without_fixed_sections_it_stretches_alike(self):
        c = self.comp()
        self.assertAlmostEqual(transitions.tau(c, 1.5 * S, 3 * S), self.U / 2)

    def test_a_fixed_flash_keeps_its_length(self):
        c = self.comp((self.U * 4 // 10, self.U * 6 // 10))     # 40 - 60 %: 0.2 s in every overlap
        T = 3 * S                                                # 2.8 s for the other 80 %: 3.5 s per transition second
        k = (T - 0.2 * S) / (0.8 * self.U)
        self.assertAlmostEqual(transitions.tau(c, 0, T), 0)
        self.assertAlmostEqual(transitions.tau(c, 0.4 * self.U * k, T), self.U * 0.4, delta=1)
        self.assertAlmostEqual(transitions.tau(c, 0.4 * self.U * k + 0.1 * S, T), self.U * 0.5, delta=1)    # 0.1 s into the flash: its middle
        self.assertAlmostEqual(transitions.tau(c, 0.4 * self.U * k + 0.2 * S, T), self.U * 0.6, delta=1)
        self.assertAlmostEqual(transitions.tau(c, T, T), self.U, delta=1)

    def test_too_short_an_overlap_squeezes_all_alike(self):
        c = self.comp((0, self.U // 2))
        self.assertAlmostEqual(transitions.tau(c, 0.2 * S, 0.4 * S), self.U / 2)

    def test_sections_merge_and_free_again(self):
        c = self.comp((100, 300), (250, 500))
        self.assertEqual(c[transitions.FIXED], [[100, 500]])
        edit.set_transition_fixed(c, 200, 300, on=False)
        self.assertEqual(c[transitions.FIXED], [[100, 200], [300, 500]])
        edit.set_transition_fixed(c, 0, self.U, on=False)
        self.assertNotIn(transitions.FIXED, c)
        with self.assertRaises(edit.EditError):
            edit.set_transition_fixed({"kind": "compound"}, 0, 10)
