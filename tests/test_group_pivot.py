"""群組的中心點 (kiasecut/grouppivot.py): a new group turns and scales about the middle of what is in it, and an old one can be
made to (中心點移到內容中央) - nothing on the canvas moves as it is set, nor anything that goes by where the group is."""
import copy
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, canvasgeo, edit, grouppivot, layoutrun, parenting, pathfollow, project  # noqa: E402
from test_align_space import scene  # noqa: E402
from test_edit import S, clip  # noqa: E402
from test_path_follow import scene as path_scene  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H, FPS = 1920, 1080, 30.0
CORNER = ((200, 150), (400, 250))                    # (their outline's middle: 300, 200)


def keys(*pairs):
    return {"keys": [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in pairs]}


def extents(p, gid, T=0):
    """Group gid's outline (left, right, top, bottom) as it is seen at the level's time T: what it is bound to and follows worked in."""
    view = pathfollow.resolved(p)
    g = edit.find(view, gid)[1]
    return canvasgeo.layer_box(g, W, H, T - edit.abs_start(view, gid), FPS).extents()


def middle(e):
    return (e[0] + e[1]) / 2, (e[2] + e[3]) / 2


class Case(unittest.TestCase):
    def same(self, a, b, tol=0.05, msg=None):
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), tol, f"{msg or ''} {a} {b}")

    def corner(self, *more, **tf):
        """Two clips in the top left corner in a group whose pivot is the canvas's middle, as groups were made before."""
        p, _pv = scene(*CORNER, *more)
        g = edit.make_group(p, p, ["k0", "k1"])
        g["transform"].pop("pivot_x", None)
        g["transform"].pop("pivot_y", None)
        g["transform"].update(tf)
        return p, g


class NewGroup(Case):
    def test_it_turns_and_scales_about_the_middle_of_its_content(self):
        p, _pv = scene(*CORNER)
        before = [canvasgeo.Box(edit.find(p, k)[1], W, H, 0).extents() for k in ("k0", "k1")]
        g = edit.make_group(p, p, ["k0", "k1"])
        b = canvasgeo.layer_box(g, W, H, 0, FPS)
        kids = {k.clip["id"]: k for k in b.kids}
        for cid, was in zip(("k0", "k1"), before):                      # (nothing moves as it is made)
            pts = [b.gxf.map(q) for q in kids[cid].corners()]
            self.same((min(q.x() for q in pts), max(q.x() for q in pts), min(q.y() for q in pts), max(q.y() for q in pts)), was, 1e-6)
        self.assertEqual((g["transform"]["x"], g["transform"]["y"]), (0.0, 0.0))
        for tf in ({"rotation": 90.0}, {"scale": 2.0}, {"rotation": -35.0, "scale": 0.5, "scale_y": 3.0}, {"flip_h": True}):
            q = copy.deepcopy(p)
            edit.find(q, g["id"])[1]["transform"].update(tf)
            self.same(middle(extents(q, g["id"])), (300.0, 200.0), msg=tf)

    def test_what_shows_at_the_playhead_counts(self):
        p, _pv = scene(*CORNER, (1500, 900))
        edit.find(p, "k2")[1]["start_us"] = S // 2                       # (it comes half a second later)
        edit.find(p, "k0")[1]["transform"]["x"] = keys((0, (200 - 960) / 960), (S, (1000 - 960) / 960))
        for t, want in ((0, (300.0, 200.0)), (int(0.75 * S), (950.0, 525.0))):
            q = copy.deepcopy(p)
            with layoutrun.playhead(t):
                g = edit.make_group(q, q, ["k0", "k1", "k2"])
            q2 = copy.deepcopy(q)
            edit.find(q2, g["id"])[1]["transform"]["rotation"] = 180.0
            self.same(middle(extents(q2, g["id"], t)), want, msg=t)

    def test_a_hidden_track_does_not_count(self):
        p, _pv = scene(*CORNER, (1500, 900))
        edit.find(p, "k2")[0]["hidden"] = True
        g = edit.make_group(p, p, ["k0", "k1", "k2"])
        self.assertEqual([bool(t.get("hidden")) for t in g["tracks"]], [False, False, True])
        g["transform"]["rotation"] = 90.0
        self.same(middle(extents(p, g["id"])), (300.0, 200.0))

    def test_nothing_at_the_playhead_each_layer_at_its_nearest_moment(self):
        p, _pv = scene(*CORNER)
        edit.find(p, "k1")[1]["start_us"] = 3 * S
        for t in (2 * S, 2 * S + 1):
            q = copy.deepcopy(p)
            with layoutrun.playhead(t):
                g = edit.make_group(q, q, ["k0", "k1"])
            self.same((g["transform"]["pivot_x"], g["transform"]["pivot_y"]), ((300 - 960) / 960, (540 - 200) / 540), 1e-4)
        with layoutrun.playhead(60 * S):                               # (past its end: its last moment)
            g = edit.make_group(p, p, ["k0", "k1"])
        self.same((g["transform"]["pivot_x"], g["transform"]["pivot_y"]), ((400 - 960) / 960, (540 - 250) / 540), 1e-4)

    def test_a_gap_in_a_group_in_a_group(self):
        p, _pv = scene(*CORNER)
        edit.find(p, "k1")[1]["start_us"] = 3 * S
        with layoutrun.playhead(2 * S):
            inner = edit.make_group(p, p, ["k0", "k1"])
            outer = edit.make_group(p, p, [inner["id"]])
        self.same((outer["transform"]["pivot_x"], outer["transform"]["pivot_y"]), ((300 - 960) / 960, (540 - 200) / 540), 1e-4)

    def test_a_layer_bound_to_another_counts_where_it_is_seen(self):
        p, _pv = scene((200, 150), (400, 250), (1500, 900))
        edit.set_parent(p, "k2", "k0", 0)
        g = edit.make_group(p, p, ["k0", "k1", "k2"])
        self.assertEqual(edit.find(p, "k2")[1]["parent"], "k0")
        g["transform"]["rotation"] = 90.0
        self.same(middle(extents(p, g["id"])), (850.0, 525.0))

    def test_nested_each_has_its_own(self):
        p, _pv = scene(*CORNER, (1500, 900))
        inner = edit.make_group(p, p, ["k0", "k1"])
        inner["transform"]["rotation"] = 30.0
        outer = edit.make_group(p, p, [inner["id"], "k2"])
        want = middle(extents(p, outer["id"]))
        outer["transform"].update(rotation=180.0, scale=1.5)
        self.same(middle(extents(p, outer["id"])), want)

    def test_sounds_alone_and_nothing_at_all(self):
        p = project.new()
        snd = {"id": "a", "type": "audio", "name": "a", "start_us": 0, "duration_us": S, "source_start_us": 0,
               "media": {"path": "a.mp3", "duration_us": S}, "volume": 1.0}
        p["tracks"] = [{"id": "t0", "kind": "audio", "name": "a", "clips": [snd]}]
        p = project.link(p)
        g = edit.make_group(p, p, ["a"])
        self.assertEqual([g["transform"].get(k, 0.0) for k in ("pivot_x", "pivot_y")], [0.0, 0.0])
        for t in g["tracks"]:
            t["clips"].clear()
        before = copy.deepcopy(g["transform"])
        grouppivot.place(p, p, g["id"], 0)
        with self.assertRaises(edit.EditError):
            grouppivot.to_middle(p, p, g["id"], 0)
        self.assertEqual(g["transform"], before)

    def test_a_sound_only_group_beside_a_picture_does_not_count(self):
        p, _pv = scene(*CORNER)
        p["tracks"].append({"id": "ta", "kind": "audio", "name": "a", "clips": [
            {"id": "a", "type": "audio", "name": "a", "start_us": 0, "duration_us": S, "source_start_us": 0,
             "media": {"path": "a.mp3", "duration_us": S}, "volume": 1.0}]})
        p = project.link(p)
        quiet = edit.make_group(p, p, ["a"])
        g = edit.make_group(p, p, ["k0", "k1", quiet["id"]])
        self.same((g["transform"]["pivot_x"], g["transform"]["pivot_y"]), ((300 - 960) / 960, (540 - 200) / 540), 1e-4)

    def test_a_group_already_there_is_left_alone(self):
        p, g = self.corner(rotation=20.0)
        was = copy.deepcopy(g["transform"])
        edit.make_group(p, p, [g["id"]])
        self.assertEqual(edit.find(p, g["id"])[1]["transform"], was)


class ToMiddle(Case):
    def check(self, p, gid, T=0, at=None, msg=None):
        """The pivot goes to the middle: the picture at T (and at the times `at`) stays, and it turns about the middle after that."""
        times = [T, *(at or ())]
        before = [extents(p, gid, t) for t in times]
        grouppivot.to_middle(p, p, gid, T)
        layoutrun.settle(p)
        for t, was in zip(times, before):
            self.same(extents(p, gid, t), was, msg=f"{msg} at {t}")

    def turns_about(self, p, gid, T=0):
        """The middle of the content stays where it is seen when the group is turned further."""
        def mid(q):
            view = pathfollow.resolved(q)
            g = edit.find(view, gid)[1]
            t = T - edit.abs_start(view, gid)
            flat = canvasgeo.layer_box(dict(g, transform={}), W, H, t, FPS).extents()
            r = canvasgeo.group_xf(g, W, H, t).map(QPointF(*middle(flat)))
            return r.x(), r.y()
        was, q = mid(p), copy.deepcopy(p)
        tf = edit.find(q, gid)[1]["transform"]
        tf["rotation"] = layoutrun.plus(tf.get("rotation", 0.0), 77.0)
        self.same(mid(q), was, 0.1)

    def test_one_that_is_not_turned_only_gets_a_pivot(self):
        p, g = self.corner(x=0.1, y=-0.2)
        self.check(p, g["id"])
        self.assertEqual((g["transform"]["x"], g["transform"]["y"]), (0.1, -0.2))
        self.turns_about(p, g["id"])

    def test_turned_scaled_flipped(self):
        for tf in ({"rotation": 30.0, "scale": 1.5}, {"scale": 0.4, "scale_y": 2.0}, {"rotation": 200.0, "flip_h": True},
                   {"rotation": -50.0, "pivot_x": 0.4, "pivot_y": 0.3, "anchor_x": 0.2}):
            p, g = self.corner(x=0.1, **tf)
            self.check(p, g["id"], msg=tf)
            self.turns_about(p, g["id"])
            grouppivot.to_middle(p, p, g["id"], 0)                       # (once more: it is there)

    def test_a_keyframed_position_goes_as_a_whole(self):
        p, g = self.corner(rotation=30.0, x=keys((0, 0.1), (S, 0.5)))
        self.check(p, g["id"], S // 2, (0, S // 4, int(0.9 * S)))
        self.assertEqual(len(g["transform"]["x"]["keys"]), 2)

    def test_a_keyframed_turn_holds_the_playheads_frame(self):
        p, g = self.corner(rotation=keys((0, 0.0), (S, 90.0)))
        self.check(p, g["id"], S // 2)
        self.assertEqual(len(g["transform"]["rotation"]["keys"]), 2)
        self.turns_about(p, g["id"], S // 2)

    def test_when_the_other_frames_move_it_is_known(self):
        """swings(): what is said before the button is pressed is what happens then."""
        from kiasecut import propexpr, rack

        def seen(p, gid, T):
            view = pathfollow.resolved(p)
            g, names = edit.find(view, gid)[1], rack.values(p, T)
            tf = dict(propexpr.at(g, T, names)["transform"], **parenting.seen(view["tracks"], gid, T, W, H, names))
            return canvasgeo.layer_box(dict({k: v for k, v in g.items() if k != "parent"}, transform=tf), W, H, T, FPS).extents()

        def on_path(p, g, rotate):
            path = clip("path", 0, S)
            path["asset"] = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [600, 0, 0, 0, 0, 0], [600, 500, 0, 0, 0, 0]], "closed": False}])[0]
            p["tracks"].append({"id": "tp", "kind": "video", "name": "p", "clips": [path]})
            g["transform"].update(path_id="path", path_progress=keys((0, 0.0), (S, 1.0)), path_rotate=rotate)

        def bound(p, g, **tf):
            up = clip("up", 0, S)
            up["transform"].update(tf)
            p["tracks"].append({"id": "tq", "kind": "video", "name": "q", "clips": [up]})
            parenting.bind(p["tracks"], g["id"], "up", 0, W, H)
        turn = keys((0, 0.0), (S, 90.0))
        cases = {
            "still": (False, {"rotation": 30.0, "scale": 1.5}, None),
            "a moving place": (False, {"rotation": 30.0, "x": keys((0, 0.0), (S, 0.4))}, None),
            "one key": (False, {"rotation": keys((0, 30.0))}, None),
            "keys all the same": (False, {"scale": keys((0, 1.5), (S, 1.5))}, None),
            "turned": (True, {"rotation": turn}, None),
            "scaled": (True, {"scale": keys((0, 1.0), (S, 3.0))}, None),
            "scaled one way": (True, {"scale_y": keys((0, 1.0), (S, 3.0)), "scale_link": False}, None),
            "flipped": (True, {"flip_h": keys((0, False), (S // 2, True))}, None),
            "an expression": (True, {}, lambda p, g: g.update(expr={"transform.rotation": "value + time * 30"})),
            "an expression of its opacity": (False, {"rotation": 30.0}, lambda p, g: g.update(expr={"transform.opacity": "time"})),
            "on a path": (False, {"rotation": 30.0}, lambda p, g: on_path(p, g, False)),
            "turned by a path": (True, {}, lambda p, g: on_path(p, g, True)),
            "bound": (False, {"rotation": 30.0}, lambda p, g: bound(p, g, rotation=20.0, x=keys((0, 0.0), (S, 0.3)))),
            "bound to what turns": (True, {}, lambda p, g: bound(p, g, rotation=turn)),
        }
        for name, (moves, tf, more) in cases.items():
            with self.subTest(name):
                p, g = self.corner(**tf)
                if more:
                    more(p, g)
                p = project.link(p)
                times = [int(S * k / 10) for k in range(10)]
                was = [seen(p, g["id"], T) for T in times]
                self.assertEqual(grouppivot.swings(p, g["id"]), moves)
                grouppivot.to_middle(p, p, g["id"], 0)
                off = [max(abs(a - b) for a, b in zip(seen(p, g["id"], T), w)) for T, w in zip(times, was)]
                self.assertLess(off[0], 0.05)
                (self.assertGreater if moves else self.assertLess)(max(off), 100 if moves else 0.05)

    def test_a_keyframed_pivot_goes_as_a_whole(self):
        p, g = self.corner(rotation=30.0, pivot_x=keys((0, 0.0), (S, 0.2)))
        self.check(p, g["id"], S // 2)
        self.assertEqual(len(g["transform"]["pivot_x"]["keys"]), 2)
        self.turns_about(p, g["id"], S // 2)

    def test_a_turn_by_an_expression(self):
        from kiasecut import propexpr
        p, g = self.corner(rotation=0.0)
        g["expr"] = {"transform.rotation": "90 * time"}

        def seen():
            return canvasgeo.layer_box(propexpr.at(edit.find(p, g["id"])[1], S // 2), W, H, S // 2, FPS).extents()
        was = seen()
        grouppivot.to_middle(p, p, g["id"], S // 2)
        self.same(seen(), was)

    # -- what goes by where the group is -----------------------------------------------------------------------------------------
    def test_a_clip_bound_to_the_group_stays(self):
        p, g = self.corner((1200, 700), rotation=30.0, scale=1.5, x=0.1)
        edit.set_parent(p, "k2", g["id"], 0)
        see = lambda: parenting.seen(p["tracks"], "k2", 0, W, H)
        was = see()
        self.check(p, g["id"])
        for k in ("x", "y", "rotation", "scale"):
            self.assertAlmostEqual(see()[k], was[k], 4, k)

    def test_a_group_bound_to_another_clip(self):
        p, g = self.corner((1200, 700), rotation=30.0, scale=1.5)
        edit.find(p, "k2")[1]["transform"].update(rotation=40.0, scale=0.3, flip_v=True)
        edit.set_parent(p, g["id"], "k2", 0)
        self.check(p, g["id"])

    def test_a_group_that_follows_a_path(self):
        for more in ({}, {"path_rotate": True}):
            p, _f, path = path_scene()
            path["transform"]["rotation"] = 25.0
            edit.find(p, "fol")[1]["transform"].update(scale=0.1, x=0.3)
            g = edit.make_group(p, p, ["fol"])
            edit.set_path_follow(p, g["id"], "path")
            for k in ("pivot_x", "pivot_y"):
                g["transform"].pop(k, None)
            g["transform"].update(rotation=20.0, path_progress=0.3, x=0.05, **more)
            self.check(p, g["id"], msg=more)
            self.assertEqual(g["transform"]["path_id"], "path")

    def test_a_group_that_is_a_layer_of_a_layout(self):
        for tf in ({}, {"scale": 1.5}, {"rotation": 30.0}, {"rotation": 30.0, "scale": 1.5}):
            p, g = self.corner((1200, 700), **tf)
            outer = edit.make_group(p, p, [g["id"], "k2"])
            layoutrun.add(p, p, outer["id"], 0)
            layoutrun.settle(p)

            def seen():
                o = canvasgeo.layer_box(edit.find(p, outer["id"])[1], W, H, 0, FPS)
                return [b.extents() for b in sorted(o.kids, key=lambda b: b.clip["id"])]
            was = seen()
            grouppivot.to_middle(p, p, g["id"], 0)
            layoutrun.settle(p)
            for a, b in zip(seen(), was):
                self.same(a, b, msg=tf)

    def refused(self, p, gid):
        g = edit.find(p, gid)[1]
        was = copy.deepcopy(g["transform"])
        with self.assertRaises(edit.EditError) as e:
            grouppivot.to_middle(p, p, gid, 0)
        self.assertEqual(g["transform"], was)
        return str(e.exception)

    def test_a_position_that_cannot_be_changed_is_refused(self):
        p, g = self.corner(rotation=30.0)
        g["expr"] = {"transform.x": "value + 10"}
        self.refused(p, g["id"])
        g["transform"]["rotation"] = 0.0                                 # (nothing to make up for: it can be done)
        self.check(p, g["id"])
        g["expr"] = {"transform.pivot_x": "0.2"}
        self.refused(p, g["id"])

    def test_a_camera_looking_at_it_is_refused(self):
        p, g = self.corner(rotation=30.0)
        cam = clip("cam", 0, S)
        cam["camera"] = {"on": True, "look_at": g["id"]}
        p["tracks"].append({"id": "tc", "kind": "video", "name": "v", "clips": [cam]})
        edit.make_group(p, p, ["cam"])                                   # (in a group of its own: this level is no scene)
        self.assertIn("相機", self.refused(p, g["id"]))
        g["transform"]["rotation"] = 0.0                                 # (nothing moves: nor does the camera)
        grouppivot.to_middle(p, p, g["id"], 0)

    def test_in_a_3d_scene_there_is_no_pivot(self):
        p, g = self.corner(rotation=30.0)
        p["camera"] = {"on": True}
        self.assertIn("3D", self.refused(p, g["id"]))
        new = edit.make_group(p, p, [g["id"]])
        self.assertNotIn("pivot_x", new["transform"])

    def test_the_object_others_count_their_place_from_is_refused(self):
        p, g = self.corner((1200, 700), rotation=30.0)
        outer = edit.make_group(p, p, [g["id"], "k2"])
        edit.set_group_anchor(p, outer["id"], True)
        self.refused(p, g["id"])
        edit.set_group_anchor(p, outer["id"], False)
        grouppivot.to_middle(p, p, g["id"], 0)

    def test_a_position_a_component_sets_is_refused(self):
        p, g = self.corner(rotation=30.0)
        c = edit.make_compound(p, p, [g["id"]], component=True)
        comp = c["compound"]
        comp["params"] = [{"id": "p1", "name": "X", "type": "number", "value": 0.0, "binds": [[g["id"], "transform.x"]]}]
        with self.assertRaises(edit.EditError):
            grouppivot.to_middle(p, comp, g["id"], 0)

    def test_only_groups(self):
        p, _pv = scene(*CORNER)
        with self.assertRaises(edit.EditError):
            grouppivot.to_middle(p, p, "k0", 0)

    def test_undo_is_one_step(self):
        p, g = self.corner(rotation=30.0, scale=1.5)
        h = edit.History(p)
        was = copy.deepcopy(edit.find(p, g["id"])[1]["transform"])
        h.do("x", lambda root: grouppivot.to_middle(root, root, g["id"], 0))
        now = edit.find(p, g["id"])[1]["transform"]
        self.assertNotEqual((now["pivot_x"], now["x"]), (was.get("pivot_x"), was["x"]))
        self.assertEqual(len(h.undo_stack), 1)
        h.undo()
        self.assertEqual(edit.find(p, g["id"])[1]["transform"], was)


class AfterALayout(Case):
    def test_the_middle_is_taken_once_the_layers_are_in_their_places(self):
        p, _pv = scene(*CORNER, (700, 600))
        g = edit.make_group(p, p, ["k0", "k1", "k2"])
        layoutrun.add(p, p, g["id"], 0)
        grouppivot.place(p, p, g["id"], 0)                               # (before what the undo history does after an edit: settle)
        layoutrun.settle(p)
        mid = middle(extents(p, g["id"]))
        self.assertGreater(math.dist(mid, (450.0, 375.0)), 50)           # (they did move)
        g["transform"]["rotation"] = 180.0
        self.same(middle(extents(p, g["id"])), mid)


if __name__ == "__main__":
    unittest.main()
