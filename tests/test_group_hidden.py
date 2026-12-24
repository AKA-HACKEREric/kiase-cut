"""Clips of hidden tracks and groups: what is not seen stays unseen and what is seen stays seen, as they are put in a group, taken
out of it, moved in and moved out."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import canvasgeo, edit, project  # noqa: E402
from test_align_space import scene  # noqa: E402
from test_edit import S  # noqa: E402


def shown(p):
    """The ids of the clips that are seen."""
    out = set()

    def walk(tracks, on):
        for t in tracks:
            for c in t["clips"]:
                here = on and not t.get("hidden")
                if project.is_group(c):
                    walk(c["tracks"], here)
                elif here:
                    out.add(c["id"])
    walk(p["tracks"], True)
    return out


class Hidden(unittest.TestCase):
    def scene(self, *hide):
        """k0, k1, k2, k3 on a track each, bottom first; those of `hide` hidden."""
        p, _pv = scene((200, 150), (400, 250), (900, 500), (1500, 900))
        for k in hide:
            edit.find(p, k)[0]["hidden"] = True
        return p

    def test_into_a_group_and_out_again(self):
        for hide in ((), ("k0",), ("k1",), ("k2",), ("k0", "k1"), ("k0", "k2"), ("k1", "k2"), ("k0", "k1", "k2")):
            with self.subTest(hide):
                p = self.scene(*hide)
                was = shown(p)
                g = edit.make_group(p, p, ["k0", "k1", "k2"])
                self.assertEqual(shown(p), was, "grouped")
                edit.ungroup(p, p, g["id"])
                self.assertEqual(shown(p), was, "ungrouped")

    def test_nested(self):
        p = self.scene("k0")
        inner = edit.make_group(p, p, ["k0", "k1"])
        outer = edit.make_group(p, p, [inner["id"], "k2"])
        self.assertEqual(shown(p), {"k1", "k2", "k3"})
        edit.ungroup_many(p, p, [outer["id"], inner["id"]])
        self.assertEqual(shown(p), {"k1", "k2", "k3"})

    def test_all_hidden_without_room_on_their_track(self):
        p = self.scene("k0", "k1")
        t, other = edit.find(p, "k2")
        t["clips"].remove(other)
        other["start_us"] = S
        edit.find(p, "k1")[0]["clips"].append(other)                     # (in the way of a group as long as k0)
        edit.find(p, "k0")[1]["duration_us"] = 2 * S
        g = edit.make_group(p, p, ["k0", "k1"])
        self.assertTrue(edit.find(p, g["id"])[0].get("hidden"))
        self.assertEqual(shown(p), {"k3"})

    def test_shown_again_as_one_when_all_of_it_was_hidden(self):
        p = self.scene("k0", "k1")
        g = edit.make_group(p, p, ["k0", "k1"])
        edit.find(p, g["id"])[0].pop("hidden")
        self.assertEqual(shown(p), {"k0", "k1", "k2", "k3"})

    def test_a_hidden_one_is_no_part_of_the_groups_middle(self):
        p = self.scene("k0")
        g = edit.make_group(p, p, ["k0", "k1"])
        at = canvasgeo.layer_box(g, 1920, 1080, 0, 30.0).pivot_pt()
        self.assertAlmostEqual(at.x(), 400, delta=0.01)
        self.assertAlmostEqual(at.y(), 250, delta=0.01)

    def test_moved_in_and_out(self):
        for hide, moved in ((("k0",), "k2"), (("k2",), "k2"), (("k0", "k2"), "k2")):
            with self.subTest(hide):
                p = self.scene(*hide)
                edit.find(p, "k2")[1]["start_us"] = 5 * S                # (there is room for it on every track of the group)
                g = edit.make_group(p, p, ["k0", "k1"])
                was = shown(p)
                edit.move_into_group(p, p, [moved], g["id"])
                self.assertEqual(shown(p), was, "in")
                edit.move_out_of_group(p, p, [moved])
                self.assertEqual(shown(p), was, "out")

    def test_out_of_a_group_that_is_hidden_as_a_whole(self):
        p = self.scene()
        g = edit.make_group(p, p, ["k0", "k1"])
        h = edit.make_group(p, p, ["k2"])
        edit.find(p, g["id"])[0]["hidden"] = True
        self.assertEqual(shown(p), {"k2", "k3"})
        edit.move_out_of_group(p, p, ["k0"])
        self.assertEqual(shown(p), {"k2", "k3"})
        edit.move_into_group(p, p, ["k1"], h["id"])
        self.assertEqual(shown(p), {"k2", "k3"})

    def test_dropped_on_a_hidden_track_of_the_group_it_goes_there(self):
        p = self.scene("k0")
        edit.find(p, "k2")[1]["start_us"] = 5 * S
        g = edit.make_group(p, p, ["k0", "k1"])
        dark = next(t for t in g["tracks"] if t.get("hidden"))
        edit.move_into_group(p, p, ["k2"], g["id"], track_id=dark["id"])
        self.assertIs(edit.find(p, "k2")[0], dark)

    def test_nothing_hidden_is_as_ever(self):
        p = self.scene()
        g = edit.make_group(p, p, ["k0", "k1"])
        self.assertIs(edit.find(p, g["id"])[0], p["tracks"][1])          # (on the topmost track they used)
        self.assertFalse(any("hidden" in t for t in g["tracks"]))
        edit.ungroup(p, p, g["id"])
        self.assertFalse(any("hidden" in t for t in p["tracks"]))


if __name__ == "__main__":
    unittest.main()
