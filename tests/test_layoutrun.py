"""自動排版 in KiaseCut (kiasecut/layoutrun.py): a group laid out by how big its layers are by themselves - stored at each edit
while nothing in it changes with time, worked out for the frame drawn when something does (a clock, a size with keyframes, layers
that come and go): the frame alone says where everything is."""
import copy
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])

from kiasecut import assets, canvasgeo, components, edit, framecache, glrender, gpu, layoutrun, layoutslide, library, project, render, renderexport, stillspans, textnodes, textvars, userlib  # noqa: E402

S = 1_000_000
W, H, FPS = 1920, 1080, 30.0
LONG = 4 * S


def shape(p, w, h, x=0.0, y=0.0, start=0, long=LONG, **tf):
    """A rectangle of the project's open timeline, on a track of its own."""
    a = assets.make(assets.get("shape.rect"), "#336699", "#000000", W, H)
    a.update(w=float(w), h=float(h))
    c = library.clip_from(assets.item(a, "rect.svg"), start)
    c["asset"] = a
    c.update(id=edit.new_clip_id(), duration_us=long)
    c["transform"] = {"x": x, "y": y, "scale": 1.0, "rotation": 0.0, "opacity": 1.0, **tf}
    edit.add_track(p, "video")["clips"].append(c)
    return c


def words(p, text, long=LONG, start=0, **tx):
    c = edit.add_text(p, start, text, long, edit.add_track(p, "video")["id"])
    c["text"].update(tx)
    return c


class Case(unittest.TestCase):
    def setUp(self):
        self.p = project.new(W, H, fps=FPS)
        self.h = edit.History(self.p)

    def lay(self, *clips, **s):
        """The group of these clips (the last made on top: the first in the layout) laid out by s; its layers by id."""
        def fn(root):
            g = edit.make_group(root, root, [c["id"] for c in clips])
            g["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "at": [100.0, 200.0], **s}
            return g["id"]
        self.gid = self.h.do("x", fn)
        return self.g

    @property
    def g(self):
        return edit.find(self.p, self.gid)[1]

    def do(self, fn):
        return self.h.do("x", fn)

    def at(self, frame, g=None):
        """{id: (left, top, right, bottom)} of the group's layers as drawn at a frame."""
        g = g or self.g
        t = round(frame / FPS * S)
        tracks = render.group_content(g, W, H, project.source_time(g, t), FPS)["tracks"]
        return {c["id"]: self.box(c, project.source_time(g, t) - c["start_us"]) for tr in tracks for c in tr["clips"]
                if render.on_frame(c, project.source_time(g, t), FPS)}

    @staticmethod
    def box(c, t):
        l, r, top, b = canvasgeo.layer_box(c, W, H, t, FPS).extents()
        return round(l, 1), round(top, 1), round(r, 1), round(b, 1)


class StillTests(Case):
    def test_the_box_round_the_words_grows_with_them(self):
        back, tx = shape(self.p, 50, 50), words(self.p, "one")
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        self.lay(back, tx, pad=[10, 20, 10, 20])
        a = self.at(0)
        self.assertAlmostEqual(a[back["id"]][0], 100, delta=0.2)
        self.assertAlmostEqual(a[back["id"]][2] - a[back["id"]][0], a[tx["id"]][2] - a[tx["id"]][0] + 40, delta=0.2)
        self.do(lambda root: edit.find(root, tx["id"])[1]["text"].update(content="one and many more"))
        b = self.at(0)
        self.assertGreater(b[back["id"]][2], a[back["id"]][2] + 100)
        self.assertAlmostEqual(b[back["id"]][2] - b[back["id"]][0], b[tx["id"]][2] - b[tx["id"]][0] + 40, delta=0.2)
        self.assertAlmostEqual(b[back["id"]][0], 100, delta=0.2)
        self.assertIs(render.group_content(self.g, W, H, 0, FPS)["tracks"], self.g["tracks"])      # (nothing to work out as it plays)
        self.h.undo()
        self.assertEqual(self.at(0), a)
        self.h.redo()
        self.assertEqual(self.at(0), b)

    def test_it_grows_from_the_side_it_is_aligned_to(self):
        for align, left in (("start", 500.0), ("center", 450.0), ("end", 400.0)):
            self.setUp()
            a = shape(self.p, 100, 50)
            self.lay(a, align=[align, "start"], at=[500.0, 200.0])
            self.assertAlmostEqual(self.at(0)[a["id"]][0], left, delta=0.1)
            self.do(lambda root: edit.find(root, a["id"])[1]["asset"].update(w=300.0))
            self.assertAlmostEqual(self.at(0)[a["id"]][0], 500 - (500 - left) * 3, delta=0.1)

    def test_scale_and_rotation_move_nothing_else(self):
        a, b, c = shape(self.p, 100, 50), shape(self.p, 80, 50), shape(self.p, 60, 50)
        self.lay(a, b, c)                                         # (top first: c, b, a)
        was = self.at(0)
        self.assertEqual([was[k["id"]][0] for k in (c, b, a)], [100.0, 170.0, 260.0])
        self.do(lambda root: edit.find(root, b["id"])[1]["transform"].update(scale=2.0, rotation=30.0))
        now = self.at(0)
        self.assertEqual((now[a["id"]], now[c["id"]]), (was[a["id"]], was[c["id"]]))
        mid = lambda r: ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
        for u, v in zip(mid(now[b["id"]]), mid(was[b["id"]])):
            self.assertAlmostEqual(u, v, delta=0.1)

    def test_the_scale_it_came_with_counts(self):
        a, b = shape(self.p, 80, 50), shape(self.p, 100, 50, scale=2.0)
        b["layout"] = {"base": [2.0, 2.0]}
        self.lay(a, b)
        self.assertEqual([self.at(0)[k["id"]][0] for k in (b, a)], [100.0, 310.0])

    def test_a_group_in_it_is_as_big_as_its_layers(self):
        a, b, c = shape(self.p, 100, 50, x=0.5, y=0.2), shape(self.p, 100, 50, x=0.6, y=-0.3), shape(self.p, 40, 40)
        inner = self.do(lambda root: edit.make_group(root, root, [a["id"], b["id"]])["id"])
        self.lay(c, edit.find(self.p, inner)[1])
        got = self.at(0)
        w = 0.1 * W / 2 + 100
        self.assertAlmostEqual(got[c["id"]][0], 100, delta=0.2)
        self.assertAlmostEqual(got[inner][0], 150, delta=0.2)
        self.assertAlmostEqual(got[inner][2], 150 + w, delta=0.2)

    def test_a_layer_placed_by_something_else_is_left_alone(self):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50, x=0.5)
        b["layout"] = {"absolute": True}
        c = shape(self.p, 80, 50, x=0.2)
        c["expr"] = {"transform.x": "sin(time)"}
        self.lay(a, b, c)
        self.assertEqual(self.at(0)[a["id"]][0], 100.0)
        self.assertEqual(edit.find(self.p, b["id"])[1]["transform"]["x"], 0.5)
        self.assertEqual(edit.find(self.p, c["id"])[1]["transform"]["x"], 0.2)

    def test_it_is_not_counted_from_the_bottom_object_too(self):
        a, b = shape(self.p, 100, 50, x=0.3), shape(self.p, 80, 50)
        self.lay(a, b)
        with self.assertRaises(edit.EditError):
            self.do(lambda root: edit.set_group_anchor(root, self.gid, True))

    def test_what_was_not_made_here_is_not_touched(self):
        a, b = shape(self.p, 100, 50, x=0.3), shape(self.p, 80, 50, x=-0.3)
        g = self.lay(a, b)
        s = {k: v for k, v in g["compound"]["auto_layout"].items() if k not in ("basis", "at")}
        self.h.undo()
        edit.find(self.p, a["id"])
        gid = self.do(lambda root: (lambda k: (k["compound"].update(auto_layout=s), k["id"])[1])(edit.make_group(root, root, [a["id"], b["id"]])))
        before = project.dumps(self.p["compounds"])
        self.do(lambda root: None)
        self.assertEqual(project.dumps(self.p["compounds"]), before)
        g = edit.find(self.p, gid)[1]
        self.assertIs(render.group_content(g, W, H, 0, FPS)["tracks"], g["tracks"])

    def test_the_file_says_who_can_read_it(self):
        a = shape(self.p, 100, 50)
        need = lambda: project.stamp_version(__import__("json").loads(project.dumps(self.p)))["min_reader"]
        self.assertLess(need(), project.LAYOUT_READER)
        self.lay(a)
        self.assertEqual(need(), project.LAYOUT_READER)


class OffsetTests(Case):
    """相對位置: how far from its place a layer is seen - it moves nothing else."""

    def two(self, **tf):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50, **tf)           # (b first in the layout)
        self.lay(a, b)
        return a["id"], b["id"]

    def set(self, cid, key, v, t=None):
        self.do(lambda root: edit.set_param(root, cid, "transform", key, v, t))

    def test_a_number(self):
        a, b = self.two()
        self.assertEqual((self.at(0)[b][0], self.at(0)[a][0]), (100.0, 190.0))
        self.set(b, "lay_x", 0.1)
        self.set(b, "lay_y", 0.2)
        self.assertEqual((self.at(0)[b][:2], self.at(0)[a][:2]), ((196.0, 92.0), (190.0, 200.0)))
        c = edit.find(self.p, b)[1]["transform"]
        self.assertEqual(round((c["x"] + 1) * W / 2), 140)                     # (x says where the layout has it)

    def test_keyframes(self):
        a, b = self.two()
        self.do(lambda root: edit.toggle_key(root, b, "transform", "lay_x", 0))
        self.set(b, "lay_x", -0.5, 0)
        self.set(b, "lay_x", 0.0, S)
        self.assertEqual([self.at(f)[b][0] for f in (0, 15, 30, 60)], [100 - 480.0, 100 - 240.0, 100.0, 100.0])
        self.assertEqual({self.at(f)[a][0] for f in (0, 15, 30, 60)}, {190.0})
        self.assertFalse(layoutrun.group_varies(self.g))                       # (it is no reason to lay out each frame)
        self.do(lambda root: edit.split(root, self.gid, S // 2))              # (its keys go along as any other's)
        halves = [c for t in self.p["tracks"] for c in t["clips"] if project.is_group(c)]
        self.assertEqual(len(halves), 2)
        self.assertEqual(self.at(0, next(g for g in halves if g["start_us"]))[b][0], 100 - 240.0)

    def test_keyframes_of_the_position_it_came_with(self):
        a, b = self.two(x={"keys": [[0, -0.5, 0, 0, 0, 0], [S, 0.1, 0, 0, 0, 0]]})
        tf = edit.find(self.p, b)[1]["transform"]
        self.assertFalse(isinstance(tf["x"], dict))
        self.assertEqual([round(k[1], 3) for k in tf["lay_x"]["keys"]], [-0.6, 0.0])       # (its place: where it rests)
        self.assertEqual([self.at(f)[b][0] for f in (0, 30)], [100 - 0.6 * 960, 100.0])
        self.assertEqual(self.at(0)[a][0], 190.0)

    def test_popping_in(self):
        a, b = self.two()
        self.do(lambda root: edit.find(root, b)[1]["transform"].update(
            scale={"keys": [[0, 0.0, 0, 0, 0, 0], [S, 1.0, 0, 0, 0, 0]]}, rotation={"keys": [[0, -90.0, 0, 0, 0, 0], [S, 0.0, 0, 0, 0, 0]]}))
        self.assertEqual([self.at(f)[a] for f in (0, 10, 30)], [self.at(60)[a]] * 3)
        for f in (5, 10, 30):
            l, t, r, bot = self.at(f)[b]
            self.assertAlmostEqual((l + r) / 2, 140, delta=0.1)
            self.assertAlmostEqual((t + bot) / 2, 225, delta=0.1)

    def test_out_of_the_layout_it_stays_where_it_is_seen(self):
        for how in ("absolute", "remove", "ungroup", "out", "group"):
            self.setUp()
            a, b = shape(self.p, 100, 50), shape(self.p, 80, 50, start=S, long=2 * S)
            self.lay(a, b)
            a, b = a["id"], b["id"]
            for cid, key, v in ((a, "lay_x", 0.1), (b, "lay_y", 0.3)):
                self.set(cid, key, v)
            f = 45
            was, t = self.at(f), round(f / FPS * S)
            with layoutrun.playhead(t):
                self.do({"absolute": lambda r: layoutrun.change_layer(r, r, a, "absolute", True, t),
                         "remove": lambda r: layoutrun.remove(r, r, self.gid, t),
                         "ungroup": lambda r: edit.ungroup(r, r, self.gid),
                         "out": lambda r: edit.move_out_of_group(r, r, [a]),
                         "group": lambda r: edit.make_group(r, r, [a])}[how])
            c = edit.find(self.p, a)[1]
            self.assertEqual(self.box(c, t), was[a], how)
            self.assertFalse(layoutrun.relative(c))
            self.assertNotIn("lay_x", c["transform"])


class OrderTests(Case):
    def test_one_takes_the_place_of_another(self):
        """It goes where the other is, and those between move up by one - the way it came from."""
        a, b, c = shape(self.p, 100, 50), shape(self.p, 80, 50), shape(self.p, 60, 50)
        late = shape(self.p, 40, 50, start=2 * S, long=S)                # (on the first one's track, later)
        c["duration_us"] = S
        self.p["tracks"][:] = [t for t in self.p["tracks"] if late not in t["clips"]]
        next(t for t in self.p["tracks"] if c in t["clips"])["clips"].append(late)
        self.lay(a, b, c, late)
        order = lambda f: [cid for cid, r in sorted(self.at(f).items(), key=lambda kv: kv[1][0])]
        self.assertEqual((order(0), order(75)), ([c["id"], b["id"], a["id"]], [late["id"], b["id"], a["id"]]))
        t = 0
        x, y = self.at(0)[a["id"]][0] + 5, 225
        self.assertEqual(layoutrun.layer_at(self.p, self.p, c["id"], x, y, t), a["id"])
        self.assertIsNone(layoutrun.layer_at(self.p, self.p, c["id"], 900, 900, t))
        self.assertIsNone(layoutrun.layer_at(self.p, self.p, c["id"], 105, 225, t))         # (itself)
        self.do(lambda root: layoutrun.put_at(root, root, c["id"], a["id"]))          # (the first onto the last)
        self.assertEqual((order(0), order(75)), ([b["id"], a["id"], c["id"]], [b["id"], a["id"], late["id"]]))
        self.do(lambda root: layoutrun.put_at(root, root, c["id"], b["id"]))          # (the last onto the first)
        self.assertEqual(order(0), [c["id"], b["id"], a["id"]])
        self.do(lambda root: layoutrun.put_at(root, root, c["id"], b["id"]))          # (onto the next one)
        self.assertEqual(order(0), [b["id"], c["id"], a["id"]])
        self.h.undo()
        self.assertEqual(order(0), [c["id"], b["id"], a["id"]])


class RunningTests(Case):
    def clock(self, nodes=False, **s):
        back, tx = shape(self.p, 50, 50), words(self.p, "{T}")
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        tx["text"]["vars"] = [{"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"}]
        if nodes:
            tx["text"]["nodes"] = textnodes.new("e1")
        return self.lay(back, tx, pad=[10, 20, 10, 20], **s), back["id"], tx["id"]

    def test_the_box_follows_a_clock(self):
        for nodes in (False, True):
            self.setUp()
            _g, back, tx = self.clock(nodes)
            before, after = self.at(59), self.at(60)              # (9:59 -> 10:00)
            self.assertGreater(after[back][2] - after[back][0], before[back][2] - before[back][0] + 10)
            for got in (before, after):
                self.assertAlmostEqual(got[back][2] - got[back][0], got[tx][2] - got[tx][0] + 40, delta=0.2)
                self.assertAlmostEqual(got[tx][0], 120, delta=0.2)

    def test_a_frame_is_the_same_whichever_came_before(self):
        self.clock()
        there = {f: self.at(f) for f in range(50, 70)}
        self.assertEqual({f: self.at(f) for f in reversed(range(50, 70))}, there)

    def test_drawing_leaves_the_project_as_it_is(self):
        self.clock()
        before = project.dumps(self.p)
        self.at(80)
        self.assertEqual(project.dumps(self.p), before)

    def test_a_layer_takes_room_while_it_is_there(self):
        a = shape(self.p, 100, 50)
        b = shape(self.p, 80, 50, start=S, long=S)
        self.lay(a, b)
        first = lambda f: self.at(f)[a["id"]][0]
        self.assertEqual([first(f) for f in (0, 29, 30, 59, 60)], [100.0, 100.0, 190.0, 190.0, 100.0])
        self.assertTrue(layoutrun.group_varies(self.g))

    def test_a_size_with_keyframes(self):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50)
        b["asset"]["w"] = {"keys": [[0, 80.0, 0, 0, 0, 0], [S, 280.0, 0, 0, 0, 0]]}
        self.lay(a, b)
        self.assertEqual([self.at(f)[a["id"]][0] for f in (0, 15, 30)], [190.0, 290.0, 390.0])

    def test_the_halves_of_a_group_that_was_cut(self):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50, long=2 * S)
        self.lay(a, b)
        whole = {f: self.at(f)[a["id"]] for f in (59, 60, 90)}
        right = dict(self.g, start_us=0, source_start_us=2 * S, duration_us=2 * S)
        self.assertEqual(self.at(0, right)[a["id"]], whole[60])
        self.assertEqual(self.at(30, right)[a["id"]], whole[90])

    def test_values_being_dragged(self):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50)
        self.lay(a, b)
        held = copy.deepcopy(self.g)
        next(c for tr in held["tracks"] for c in tr["clips"] if c["id"] == b["id"])["asset"]["w"] = 180.0
        self.assertEqual(self.at(0, held)[a["id"]][0], 190.0)
        with layoutrun.forcing(True):
            self.assertEqual(self.at(0, held)[a["id"]][0], 290.0)

    def test_the_picture_and_what_is_picked_are_the_same(self):
        """The renderer's picture of a clock's box ends where the layout says it does."""
        self.clock()
        for f in (59, 60):
            img = render.Renderer().render(dict(self.p, fps=FPS), f, W, H)
            y = round(self.at(f)[self.back()][1]) + 3
            lit = [x for x in range(W) if img.pixelColor(x, y).blue() > 60]
            self.assertAlmostEqual(lit[0], self.at(f)[self.back()][0], delta=1.5)
            self.assertAlmostEqual(lit[-1] + 1, self.at(f)[self.back()][2], delta=1.5)

    def back(self):
        return next(c["id"] for tr in self.g["tracks"] for c in tr["clips"] if c.get("asset"))

    def test_a_moving_layout_is_no_still_picture(self):
        _g, back, _tx = self.clock()
        self.assertEqual(stillspans.frame_spans(dict(self.p, fps=FPS), 120), [])


class SlideTests(Case):
    """補位動畫: what moves in a layout slides there; where it is at a frame is the frame's alone."""
    LINE = [[0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]]

    def lay(self, *clips, frames=10, curve=None, **s):
        return super().lay(*clips, **{"slide_us": frames / FPS * S, "slide_curve": curve or self.LINE, **s})

    def lefts(self, cid, frames):
        return [self.at(f)[cid][0] for f in frames]

    def come_and_go(self, **s):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50, start=S, long=S)       # (b, first in the row, is there in the 2nd second)
        self.lay(a, b, **s)
        return a["id"], b["id"]

    def test_a_layer_that_comes_and_goes(self):
        a, b = self.come_and_go()
        self.assertEqual(self.lefts(a, (0, 29, 30, 31, 35, 40, 59)), [100.0, 100.0, 100.0, 109.0, 145.0, 190.0, 190.0])
        self.assertEqual(self.lefts(a, (60, 61, 65, 70, 100)), [190.0, 181.0, 145.0, 100.0, 100.0])
        self.assertEqual(self.lefts(b, (30, 35, 59)), [100.0] * 3)

    def test_room_made_before_it_comes(self):
        a, b = self.come_and_go(early=True)
        self.assertEqual(self.lefts(a, (19, 20, 21, 25, 29, 30, 31, 59)), [100.0, 100.0, 109.0, 145.0, 181.0, 190.0, 190.0, 190.0])
        self.assertEqual(self.lefts(a, (60, 65, 70)), [190.0, 145.0, 100.0])         # (one that goes: from then on, always)

    def test_no_length_is_a_jump(self):
        a, _b = self.come_and_go(frames=0)
        self.assertEqual(self.lefts(a, (29, 30, 59, 60)), [100.0, 190.0, 190.0, 100.0])

    def test_the_length_and_the_curve(self):
        a, _b = self.come_and_go(frames=20)
        self.assertEqual(self.lefts(a, (30, 40, 50)), [100.0, 145.0, 190.0])
        g = self.g["compound"]["auto_layout"]
        g["slide_curve"] = [[0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.5, 1.2, 0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]]
        self.assertEqual(self.lefts(a, (30, 40, 50)), [100.0, 100 + 90 * 1.2, 190.0])       # (past it and back)

    def test_a_change_while_another_runs(self):
        """One goes, and half way through that another gets wider: the two slides add up, and nothing jumps."""
        a, b, c = shape(self.p, 60, 50), shape(self.p, 80, 50, long=2 * S), shape(self.p, 100, 50, long=S)
        self.lay(a, b, c)
        got = self.lefts(a["id"], range(25, 80))
        steps = [abs(q - p) for p, q in zip(got, got[1:])]
        self.assertEqual((got[0], got[-1]), (100 + 110 + 90, 100.0))
        self.assertLessEqual(max(steps), 11.01)
        self.setUp()
        a, b, c = shape(self.p, 60, 50), shape(self.p, 80, 50, long=S + S // 6), shape(self.p, 100, 50, long=S)
        self.lay(a, b, c)
        a = a["id"]
        self.assertEqual(self.lefts(a, (30, 35, 38, 40, 45)), [300.0, 245.0, 300 - 88 - 27.0, 145.0, 100.0])

    def test_a_layer_gone_half_way(self):
        """It goes while it is on its way: the others go on, and take its room."""
        a, b, c = shape(self.p, 60, 50), shape(self.p, 80, 50, long=S + 5 * S // 30), shape(self.p, 100, 50, long=S)
        self.lay(a, b, c)
        self.assertEqual(self.lefts(b["id"], (30, 34)), [210.0, 210 - 44.0])
        self.assertNotIn(b["id"], self.at(35))
        self.assertEqual(self.lefts(a["id"], (100,)), [100.0])

    def test_words_that_get_wider(self):
        back, tx = shape(self.p, 50, 50), words(self.p, "{T}")
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        tx["text"]["vars"] = [{"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"}]
        for align, still in (("start", 0), ("end", 2)):
            self.lay(back, tx, pad=[10, 20, 10, 20], align=[align, "start"], at=[500.0, 200.0])
            a, b = self.at(59), self.at(75)
            wide = lambda r: r[2] - r[0]
            self.assertEqual(self.at(60)[back["id"]], a[back["id"]])                      # (the box is where it was)
            self.assertAlmostEqual(wide(self.at(60)[tx["id"]]), wide(b[tx["id"]]), delta=0.1)    # (the words are the new ones at once)
            self.assertAlmostEqual(wide(self.at(65)[back["id"]]), (wide(a[back["id"]]) + wide(b[back["id"]])) / 2, delta=0.2)
            self.assertEqual({self.at(f)[back["id"]][still] for f in (59, 60, 65, 75)}, {500.0})
            self.assertEqual(len({self.at(f)[tx["id"]][still] for f in (59, 60, 65, 75)}), 1)     # (the side it is held by does not shake)
            self.h.undo()

    def test_words_of_the_computers_clock(self):
        """系統時間: the same moment of the clock is the same place, and 9:59:59 -> 10:00:00 slides as any other words do."""
        back, tx = shape(self.p, 50, 50), words(self.p, "{T}")
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        tx["text"]["vars"] = [{"name": "T", "kind": "time", "source": "clock", "value": 0.0, "format": "H:mm:ss"}]
        self.lay(back, tx)
        ten = time.mktime((2026, 12, 24, 10, 0, 0, 0, 0, -1))

        def wide(f, shake=0.0):
            with textvars.clock_at(ten - 1 + (f - 30) / FPS + shake), textvars.rate_at(FPS):
                r = self.at(f)[back["id"]]
                return r[2] - r[0]
        a, b = wide(55), wide(80)
        self.assertGreater(b, a + 10)
        self.assertEqual((wide(59), wide(60)), (a, a))
        self.assertAlmostEqual(wide(65), (a + b) / 2, delta=0.2)
        self.assertEqual(wide(65, 0.004), wide(65))                          # (a frame drawn a little late)

    def test_a_subtitle_after_a_subtitle(self):
        """On one track, one ends where the next begins: the box goes from the one's width to the other's, no further - early or not."""
        for early in (False, True):
            self.setUp()
            back, a = shape(self.p, 10, 10), shape(self.p, 200, 50, long=S)
            b = shape(self.p, 260, 50, start=S)
            back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
            tr = next(t for t in self.p["tracks"] if a in t["clips"])
            other = next(t for t in self.p["tracks"] if b in t["clips"])
            other["clips"].remove(b)
            tr["clips"].append(b)
            self.lay(back, a, b, early=early)
            wide = [self.at(f)[back["id"]][2] - self.at(f)[back["id"]][0] for f in (15, 25, 29, 30, 35, 40, 60)]
            self.assertEqual([round(v) for v in wide], [200, 200, 200, 200, 230, 260, 260])

    def test_what_grows_by_keyframes_is_kept_to(self):
        a, b = shape(self.p, 60, 50), shape(self.p, 80, 50)
        b["asset"]["w"] = {"keys": [[0, 80.0, 0, 0, 0, 0], [S, 280.0, 0, 0, 0, 0]]}
        self.lay(a, b)
        for f in (0, 7, 15, 30, 40):
            got = self.at(f)
            self.assertAlmostEqual(got[a["id"]][0], got[b["id"]][2] + 10, delta=0.1)

    def test_the_offset_is_from_where_it_is_by_now(self):
        a, _b = self.come_and_go()
        self.do(lambda root: edit.set_param(root, a, "transform", "lay_x", 0.1))
        self.assertEqual(self.lefts(a, (30, 35, 40)), [196.0, 241.0, 286.0])

    def busy(self):
        """A group where everything happens, one change on top of another."""
        back, tx, a, b, c = shape(self.p, 50, 50), words(self.p, "{T}"), shape(self.p, 60, 50), \
            shape(self.p, 80, 70, start=S, long=S), shape(self.p, 90, 40, start=S + S // 5, long=S // 2)
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        tx["text"]["vars"] = [{"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss.S"}]
        tx["text"]["nodes"] = textnodes.new("e1")
        a["asset"]["h"] = {"keys": [[0, 50.0, 0, 0, 0, 0], [2 * S, 150.0, 0, 0, 0, 0]]}
        self.lay(back, tx, a, b, c, early=True, align=["center", "center"], pad=[5, 6, 7, 8], frames=12, curve=[0.42, 0.0, 0.58, 1.0])

    def test_a_frame_alone_is_as_in_playing_to_it(self):
        self.busy()
        view = dict(self.p, fps=FPS, shared_copy=True)
        frames = list(range(0, 90))

        def seen(order, one):
            """{frame: where every layer is}: one: with one store of targets, as a renderer that goes through them; else each afresh."""
            store, out = layoutslide.Kept(), {}
            for f in order:
                with layoutrun.drawing(view, store if one else layoutslide.Kept()):
                    out[f] = self.at(f)
            return out
        alone = {f: seen([f], False)[f] for f in frames}
        self.assertEqual(seen(frames, True), alone)                        # (from the first to the last)
        self.assertEqual(seen(frames[::-1], True), alone)
        self.assertEqual(seen([45, 30, 45, 33, 60, 31, 45, 0, 89, 45], True)[45], alone[45])
        self.assertGreater(len({v[next(iter(v))] for v in alone.values()}), 30)      # (and it does move)

    def test_a_frame_played_needs_one_new_target(self):
        self.busy()
        with mock.patch.object(layoutslide.Run, "rects", autospec=True, side_effect=layoutslide.Run.rects) as made:
            store = layoutslide.Kept()
            view = dict(self.p, fps=FPS, shared_copy=True)
            for f in range(50, 80):
                with layoutrun.drawing(view, store):
                    render.group_content(self.g, W, H, round(f / FPS * S), FPS)
                if f == 50:
                    first = made.call_count
        self.assertLessEqual(made.call_count - first, 29 * 3)               # (a target, and what it is without the one that comes / as tall as now)

    def test_the_same_layout_is_the_same_layers(self):
        """While nothing is on its way a frame gives the very layers the one before gave: nothing is copied again."""
        self.come_and_go()
        store, got = layoutslide.Kept(), {}
        for f in (45, 46, 50, 35, 36):
            with layoutrun.drawing(dict(self.p, fps=FPS), store):
                got[f] = render.group_content(self.g, W, H, round(f / FPS * S), FPS)["tracks"]
        self.assertIs(got[45], got[46])
        self.assertIs(got[45], got[50])
        self.assertIsNot(got[35], got[36])

    def test_the_targets_kept_have_a_limit(self):
        self.come_and_go()
        store = layoutslide.Kept()
        with mock.patch.object(layoutslide, "KEPT", 50):
            for f in range(110):
                with layoutrun.drawing(dict(self.p, fps=FPS), store):
                    self.at(f)
                self.assertLess(store.size, 50 + 40)

    def test_exports_and_the_preview_of_other_rates(self):
        """The project's frames say when things change, whatever a view counts: the same moment is the same picture."""
        a, _b = self.come_and_go()
        for fps in (30.0, 60.0, 120.0, 24.0):
            with layoutrun.drawing(dict(self.p, fps=fps, play_fps=FPS)):
                t = S + S // 6                                              # (5 frames of 30 after it came)
                tracks = render.group_content(self.g, W, H, t, fps)["tracks"]
                c = next(k for tr in tracks for k in tr["clips"] if k["id"] == a)
                self.assertAlmostEqual(self.box(c, t)[0], 145.0, delta=0.1)

    def test_the_pictures_are_the_same(self):
        """Rendered: a frame of the middle of a slide, drawn first, drawn after all before it, and in an export."""
        self.busy()
        view = dict(self.p, fps=FPS)
        pic = lambda r, f: r.render(view, f, 480, 270)
        one = render.Renderer()
        played = {f: pic(one, f) for f in range(18, 42)}
        for f in (20, 30, 33, 41):
            self.assertEqual(pic(render.Renderer(), f), played[f], f)
        if renderexport.find_ffmpeg() is None:                       # (what is drawn needs none, a file does)
            return
        with tempfile.TemporaryDirectory() as tmp:
            out = {}
            renderexport.export(json.loads(json.dumps(self.p)), os.path.join(tmp, "a.mp4"), (480, 270), FPS, 28, 34, {}, cache_dir=tmp,
                                on_picture=lambda i, im: out.__setitem__(28 + i, im.copy()))
            alone = glrender.make(None) if gpu.enabled else render.Renderer()          # (as the export's own)
            for f in (30, 33):
                want = alone.render(view, f, 480, 270).convertToFormat(out[f].format())
                self.assertEqual(want, out[f], f)

    def test_it_is_no_still_picture_while_it_slides(self):
        a, b = shape(self.p, 100, 50), shape(self.p, 80, 50, start=S, long=S)
        self.lay(a, b)
        still = lambda: stillspans.frame_spans(dict(self.p, fps=FPS), 120)
        self.assertEqual(still(), [(0, 30), (42, 60), (72, 120)])
        self.g["compound"]["auto_layout"]["early"] = True
        self.assertEqual(still()[0], (0, 19))

    def test_the_halves_of_a_group_cut_in_a_slide(self):
        a, _b = self.come_and_go()
        want = self.lefts(a, range(30, 45))
        right = dict(self.g, start_us=0, source_start_us=round(33 / FPS * S), duration_us=S)
        self.assertEqual([self.at(f, right)[a][0] for f in range(12)], want[3:])


class NestedStillTests(Case):
    """The stretches said to be one still picture (stillspans.frame_spans: the RAM preview shows all of one by one of its frames), where
    a layer of a group in the layout comes or goes: the layout slides then, though none of its own layers does."""

    @staticmethod
    def picture(p, frame, fps=FPS):
        """Where every layer is drawn at a frame, groups' too, each on the canvas it is on."""
        def level(tracks, t):
            out = []
            for tr in tracks:
                for c in tr["clips"]:
                    if not render.on_frame(c, t, fps):
                        continue
                    at = t - c["start_us"]
                    if project.is_group(c):
                        u = project.source_time(c, at)
                        out.append((c["id"], c["transform"]["x"], c["transform"]["y"], level(render.group_content(c, W, H, u, fps)["tracks"], u)))
                    else:
                        out.append((c["id"], [round(v, 2) for v in canvasgeo.layer_box(c, W, H, at, fps).extents()]))
            return out
        return level(p["tracks"], frame / fps * S)

    def wrong(self, p, frames, fps=FPS):
        """[(first, end, the first frame that is another picture)] of the still stretches that are not."""
        out = []
        for a, b in stillspans.frame_spans(dict(p, fps=fps), frames):
            first = self.picture(p, a, fps)
            bad = next((f for f in range(a + 1, b) if self.picture(p, f, fps) != first), None)
            if bad is not None:
                out.append((a, b, bad))
        return out

    def nest(self, slide, inner, start=0, long=LONG, early=False):
        """[a group of a layer and one from start on, long], c in a row; inner: that group's own layout or None. c's left edge by frame."""
        c = shape(self.p, 60, 50)
        a, b = shape(self.p, 80, 50), shape(self.p, 80, 50, x=0.2, start=start, long=long)

        def fn(root):
            g = edit.make_group(root, root, [a["id"], b["id"]])
            if inner is not None:
                g["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "at": [100.0, 200.0], **inner}
            return g["id"]
        g = edit.find(self.p, self.do(fn))[1]
        self.lay(c, g, slide_us=round(slide / FPS * S), early=early)
        return lambda f: self.at(f)[c["id"]][0]

    def test_a_layer_in_a_plain_group_comes_or_goes(self):
        for start, long in ((S, LONG - S), (0, S)):
            self.setUp()
            left = self.nest(10, None, start, long)
            self.assertNotEqual(left(30), left(35))                       # (it slides from frame 30 on, for 10)
            self.assertEqual(left(41), left(100))
            self.assertEqual(stillspans.frame_spans(dict(self.p, fps=FPS), 120), [(0, 30), (42, 120)])
            self.assertEqual(self.wrong(self.p, 120), [])

    def test_a_layer_in_a_layout_that_makes_room_early(self):
        """Both as 加入自動排版 sets them (提早讓位, 0.3 s): the one in it has done sliding when the outer one begins to."""
        nine = layoutslide.DEFAULT_US
        self.assertEqual(round(nine / S * FPS), 9)
        left = self.nest(9, {"slide_us": nine, "early": True}, S, LONG - S, early=True)
        self.assertNotEqual(left(30), left(35))
        spans = stillspans.frame_spans(dict(self.p, fps=FPS), 120)
        self.assertEqual((spans[0], spans[-1]), ((0, 20), (41, 120)))
        self.assertEqual(self.wrong(self.p, 120), [])

    def test_the_preview_keeps_what_an_export_draws(self):
        """The frames the RAM preview gives (framecache.FrameCache) are the ones drawn afresh."""
        left, kept, made = self.nest(10, None, S, LONG - S), framecache.FrameCache(1 << 20), {}
        kept.set_view(dict(project.link(copy.deepcopy(self.p)), fps=FPS, frames=120))
        for f in (30, 60):
            img = QImage(8, 8, QImage.Format_RGB32)
            made[id(img)] = (img, left(f))
            kept.put(f, 0, img)
        self.assertIsNotNone(kept.get(100, 0))                            # (one frame for all of what stands still)
        for f in range(30, 100):
            got = kept.get(f, 0)
            if got is not None:
                self.assertEqual(made[id(got)][1], left(f), f)

    def test_a_slide_that_ends_between_two_frames(self):
        """Room made early for a layer that starts between two frames: it is done at the frame the layer shows at, not at its start."""
        a, b = shape(self.p, 300, 50), shape(self.p, 280, 50, start=round(9.7 / FPS * S))
        self.lay(a, b, slide_us=round(9 / FPS * S), early=True)
        self.do(lambda root: edit.find(root, self.gid)[1].update(start_us=round(0.3 / FPS * S)))
        self.assertEqual(self.wrong(self.p, 60), [])

    def test_random_groups_in_groups(self):
        """Layouts and plain groups in one another, layers that come and go, cut and moved groups: every still stretch is one picture."""
        import random
        frames, still, slid = 60, 0, 0
        for seed in range(120):
            r = random.Random(seed)
            fps = r.choice((24.0, 30.0, 60.0))
            self.p = p = project.new(W, H, fps=fps)
            self.h = edit.History(p)
            us = lambda f: round((f + r.choice((0, 0, 0.3))) / fps * S)

            def layer():
                a = r.choice((0, 0, r.randrange(2, 40)))
                b = r.choice((frames, frames, r.randrange(a + 1, frames)))
                return shape(p, r.randrange(20, 200), r.randrange(20, 90), x=r.uniform(-0.5, 0.5), y=r.uniform(-0.5, 0.5),
                             start=us(a), long=us(b) - us(a) if b > a + 1 else us(2))["id"]

            def group(depth, laid):
                ids = [layer() for _ in range(r.randrange(1, 4))]
                if depth:
                    ids.append(group(depth - 1, r.random() < 0.5))
                r.shuffle(ids)

                def fn(root):
                    g = edit.make_group(root, root, ids)
                    if laid:
                        g["compound"]["auto_layout"] = {
                            "basis": "own", "dir": r.choice(("row", "column")), "gap": 10.0, "at": [500.0, 300.0], "early": r.random() < 0.5,
                            "slide_us": round(r.choice((0, 4, 9, 14)) / fps * S), "align": [r.choice(("start", "center", "end")), "start"]}
                    if r.random() < 0.3 and g["duration_us"] > 12 / fps * S:                # (its beginning cut off, moved)
                        cut = us(r.randrange(1, 8))
                        g["source_start_us"] = g.get("source_start_us", 0) + cut
                        g["duration_us"] -= cut
                        g["start_us"] += r.choice((0, cut))
                    return g["id"]
                return self.do(fn)
            top = group(r.choice((1, 2)), True)
            with self.subTest(seed=seed):
                self.assertEqual(self.wrong(p, frames, fps), [])
            spans = stillspans.frame_spans(dict(p, fps=fps), frames)
            still += sum(b - a for a, b in spans)
            slid += bool(layoutslide.slides(edit.find(p, top)[1]["compound"]))
        self.assertGreater(still, 120 * frames * 0.4)                   # (not all of it said to move)
        self.assertGreater(slid, 60)


class ComponentTests(Case):
    """A live component whose words run: its canvas, and with it its background, follows them in every instance."""

    def make(self, **tx):
        back, t = shape(self.p, 50, 50), words(self.p, "{T}")
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        t["text"]["vars"] = [{"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"}]

        def fn(root):
            got = edit.make_compound(root, root, [back["id"], t["id"]])
            c = got if isinstance(got, dict) else got[0]
            comp = c["compound"]
            comp.update(component=True, auto_layout={"basis": "own", "dir": "row", "size": ["hug", "hug"], "pad": [10, 20, 10, 20]})
            return c["id"]
        cid = self.do(fn)
        return edit.find(self.p, cid)[1], back["id"], t["id"]

    def test_it_grows_with_its_words(self):
        c, back, tx = self.make()
        a, b = components.content(c, 59 / FPS * S), components.content(c, 60 / FPS * S + 1)
        self.assertGreater(b["width"], a["width"] + 10)
        for got, t in ((a, 59 / FPS * S), (b, 60 / FPS * S + 1)):
            by = {k["id"]: k for tr in got["tracks"] for k in tr["clips"]}
            self.assertAlmostEqual(by[back]["asset"]["w"], got["width"], delta=0.1)
            size = canvasgeo.Box(by[tx], got["width"], got["height"], t).w
            self.assertAlmostEqual(size + 40, got["width"], delta=1.1)
        self.assertEqual(canvasgeo.base_size(c, W, H, 59 / FPS * S)[0] < canvasgeo.base_size(c, W, H, 60 / FPS * S + 1)[0], True)
        self.assertTrue(renderexport.needs_renderer(self.p))

    def test_it_slides_to_its_new_size(self):
        c, back, tx = self.make()
        c["compound"]["auto_layout"].update(slide_us=10 / FPS * S, slide_curve=SlideTests.LINE)
        wide = lambda f: components.content(c, f / FPS * S + 1)["width"]
        a, b = wide(59), wide(75)
        self.assertEqual((wide(60), wide(70)), (a, b))
        self.assertAlmostEqual(wide(65), (a + b) / 2, delta=1.1)
        got = components.content(c, 65 / FPS * S + 1)
        k = next(k for tr in got["tracks"] for k in tr["clips"] if k["id"] == back)
        self.assertEqual(k["asset"]["w"], got["width"])

    def test_an_edit_makes_its_canvas_as_big_as_its_layers(self):
        c, back, tx = self.make()
        wide = c["compound"]["width"]
        seen = canvasgeo.Box(c, W, H, 0).w
        self.assertAlmostEqual(seen, wide, delta=1.0)           # (shown as big as its layers are)
        self.do(lambda root: edit.find(root, c["id"])[1]["compound"]["auto_layout"].update(pad=[10, 60, 10, 60]))
        c = edit.find(self.p, c["id"])[1]
        self.assertEqual(c["compound"]["width"], wide + 80)
        self.assertAlmostEqual(canvasgeo.Box(c, W, H, 0).w, seen + 80, delta=1.0)


class ComponentInALayoutTests(Case):
    """A component with a layout of its own, in another layout: changed, it takes the room it needs there at that very edit."""

    def component(self, *ids, **s):
        def fn(root):
            c = edit.make_compound(root, root, list(ids), component=True)
            c["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "size": ["hug", "hug"], **s}
            return c["id"]
        return self.do(fn)

    def layer(self, cid):
        """The layer cid of any compound of the project."""
        return next(c for comp in self.p["compounds"].values() for tr in comp["tracks"] for c in tr["clips"] if c["id"] == cid)

    def fresh(self):
        """Nothing is left for another edit to put right."""
        before = project.dumps(self.p)
        self.do(lambda root: None)
        self.assertEqual(project.dumps(self.p), before)

    def test_its_neighbour_makes_room_at_the_edit(self):
        box, a = shape(self.p, 80, 80), shape(self.p, 400, 160)              # (top first: the component, the box)
        cid = self.component(a["id"])
        self.lay(box, edit.find(self.p, cid)[1], at=[760.0, 460.0])
        was = self.at(0)
        self.assertEqual((was[cid], was[box["id"]]), ((760.0, 460.0, 1160.0, 620.0), (1170.0, 460.0, 1250.0, 540.0)))
        self.do(lambda root: self.layer(a["id"])["asset"].update(w=1069.0))
        now = self.at(0)
        self.assertEqual((now[cid], now[box["id"]]), ((760.0, 460.0, 1829.0, 620.0), (1839.0, 460.0, 1919.0, 540.0)))
        self.fresh()
        self.h.undo()
        self.h.undo()
        self.assertEqual(self.at(0), was)

    def test_its_words_changed(self):
        back, t = shape(self.p, 50, 50), words(self.p, "one")
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        cid = self.component(back["id"], t["id"], pad=[10, 20, 10, 20])
        box = shape(self.p, 80, 50)
        self.lay(edit.find(self.p, cid)[1], box, at=[100.0, 500.0], dir="column")
        for text in ("one and many more words", "1", "one and"):
            self.do(lambda root: self.layer(t["id"])["text"].update(content=text))
            now, comp = self.at(0), edit.find(self.p, cid)[1]["compound"]
            self.assertAlmostEqual(now[cid][2] - now[cid][0], comp["width"], delta=0.2)
            self.assertAlmostEqual(now[cid][0], 100, delta=0.2)
            self.assertAlmostEqual(now[cid][1] - now[box["id"]][3], 10, delta=0.2)
            self.fresh()

    def test_components_in_components(self):
        """The one inside first, whatever order the project has them in; shown smaller, it takes less room."""
        for turned in (False, True):
            self.setUp()
            box, a, b = shape(self.p, 80, 50), shape(self.p, 100, 50), shape(self.p, 60, 50)
            inner = self.component(a["id"])
            self.do(lambda root: edit.find(root, inner)[1]["transform"].update(scale=edit.find(root, inner)[1]["transform"]["scale"] / 2))
            outer = self.component(inner, b["id"])
            self.lay(box, edit.find(self.p, outer)[1])
            if turned:
                self.p["compounds"] = dict(reversed(self.p["compounds"].items()))
                project.link(self.p)
            self.assertEqual([self.at(0)[k][::2] for k in (outer, box["id"])], [(100.0, 220.0), (230.0, 310.0)])        # (60 + 10 + 100 / 2)
            self.do(lambda root: self.layer(a["id"])["asset"].update(w=300.0))
            self.assertEqual([self.at(0)[k][::2] for k in (outer, box["id"])], [(100.0, 320.0), (330.0, 410.0)])
            self.fresh()


class LeavingTests(Case):
    """What was laid out becomes something no layout goes with - 畫布：自己的大小, 轉回複合片段, a group put back from the Library: the
    layout is taken away, and its layers stay where they were seen."""

    def three(self, lay_x):
        """Layers of 100, 80 and 60 px in a row from 430 on, the middle one lay_x from its place: (its id, the group's compound's)."""
        a, b, c = (shape(self.p, w, 50) for w in (100, 80, 60))
        self.lay(a, b, c, at=[430.0, 500.0])
        self.do(lambda root: edit.set_param(root, b["id"], "transform", "lay_x", lay_x, 0))
        return b["id"], self.g["compound_id"]

    def seen(self, cid, frame=0):
        """[(left, right)] on the project's canvas of the layers of clip cid as drawn at a frame, from the bottom one up."""
        c, t = edit.find(self.p, cid)[1], round(frame / FPS * S)
        comp = render.group_content(c, W, H, t, FPS) if project.is_group(c) else components.content(c, t)
        w, h = (W, H) if project.is_group(c) else (comp["width"], comp["height"])
        l, r = canvasgeo.layer_box(c, W, H, t, FPS).extents()[:2] if not project.is_group(c) else (0, W)
        k = (r - l) / w
        boxes = [canvasgeo.layer_box(q, w, h, t, FPS).extents() for tr in comp["tracks"] for q in tr["clips"]]
        return [(round(l + b[0] * k, 1), round(l + b[1] * k, 1)) for b in boxes]

    def free(self, comp):
        """Nothing of a layout is left in comp."""
        self.assertNotIn("auto_layout", comp)
        for c in (c for tr in comp["tracks"] for c in tr["clips"]):
            self.assertFalse({"layout"} & set(c) or {"lay_x", "lay_y"} & set(c["transform"]), c)

    def close(self, got, want, delta=0.2):
        self.assertEqual(len(got), len(want))
        for a, b in zip(got, want):
            self.assertAlmostEqual(a[0], b[0], delta=delta)
            self.assertAlmostEqual(a[1], b[1], delta=delta)

    def test_a_group_given_a_canvas_of_its_own(self):
        b, kid = self.three(0.1)
        self.assertEqual(self.seen(self.gid), [(590.0, 690.0), (596.0, 676.0), (430.0, 490.0)])
        self.do(lambda root: edit.set_canvas(root, kid, True, (W, H)))
        self.close(self.seen(self.gid), [(590.0, 690.0), (596.0, 676.0), (430.0, 490.0)])
        self.free(self.g["compound"])
        self.do(lambda root: edit.find(root["compounds"][kid], b)[1]["transform"].update(x=0.0))       # (it can be moved again)
        self.close(self.seen(self.gid)[1:2], [(920.0, 1000.0)])
        self.h.undo()
        self.h.undo()
        self.assertTrue(layoutrun.on(self.g["compound"]) and project.is_group(self.g))
        self.assertEqual(self.seen(self.gid)[1], (596.0, 676.0))

    def component(self, lay_x):
        ids = [shape(self.p, w, 50)["id"] for w in (100, 80, 60)]

        def fn(root):
            c = edit.make_compound(root, root, ids, component=True)
            c["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "size": ["hug", "hug"]}
            return c["id"]
        cid = self.do(fn)
        self.do(lambda root: edit.find(edit.find(root, cid)[1]["compound"], ids[1])[1]["transform"].update(lay_x=lay_x))
        return cid

    def test_a_component_back_to_a_compound(self):
        cid = self.component(0.5)
        was = self.seen(cid)
        self.assertEqual(was, [(990.0, 1090.0), (965.0, 1045.0), (830.0, 890.0)])
        self.do(lambda root: edit.unmake_component(root, edit.find(root, cid)[1]["compound_id"]))
        self.close(self.seen(cid), was)
        self.free(edit.find(self.p, cid)[1]["compound"])

    def test_a_running_box_stops_as_it_is_seen(self):
        for group in (True, False):
            self.setUp()
            back, t = shape(self.p, 50, 50), words(self.p, "{T}")
            back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
            t["text"]["vars"] = [{"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"}]
            if group:
                self.lay(back, t, pad=[10, 20, 10, 20], slide_us=10 / FPS * S)
                cid = self.gid
            else:
                def fn(root):
                    c = edit.make_compound(root, root, [back["id"], t["id"]], component=True)
                    c["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "size": ["hug", "hug"], "pad": [10, 20, 10, 20],
                                                    "align": ["center", "start"], "slide_us": 10 / FPS * S}
                    return c["id"]
                cid = self.do(fn)
            kid = edit.find(self.p, cid)[1]["compound_id"]
            for frame in (65, 90):                            # (on its way to its new size, there)
                was = self.seen(cid, frame)
                self.assertNotEqual(was[0], self.seen(cid, 0)[0])

                def fn(root):
                    layoutrun.leave(root, kid, root, round(frame / FPS * S))
                    return edit.set_canvas(root, kid, True, (W, H)) if group else edit.unmake_component(root, kid)
                for way in (fn, lambda root: layoutrun.remove(root, root, cid, round(frame / FPS * S))):      # (移除自動排版 too)
                    self.do(way)
                    self.close(self.seen(cid, frame), was, 1.1)
                    self.free(edit.find(self.p, cid)[1]["compound"])
                    self.h.undo()

    def test_a_group_from_the_library(self):
        _b, kid = self.three(0.1)
        with tempfile.TemporaryDirectory() as d:
            pack = userlib.load_compound(userlib.save_compound(d, os.path.join(d, "compounds"), "g", self.p, kid))
        c = self.do(lambda root: edit.place_library_compound(root, root, pack, None, 0))
        self.assertEqual(c["type"], "compound")
        self.close(self.seen(c["id"]), [(590.0, 690.0), (596.0, 676.0), (430.0, 490.0)])
        self.free(edit.find(self.p, c["id"])[1]["compound"])
        self.assertTrue(layoutrun.on(self.g["compound"]))                    # (the group it was saved from keeps its own)

    def test_a_project_saved_with_layers_that_could_not_be_moved(self):
        """Saved when the layout was left in them, doing nothing: put right as it is opened."""
        b, kid = self.three(0.1)
        comp = self.p["compounds"][kid]
        comp.pop("canvas")
        comp.pop("matte", None)
        comp.update(width=W, height=H)
        self.g.update(type="compound")
        p = project.link(json.loads(project.dumps(self.p)))
        self.assertTrue(layoutrun.settle(p))
        self.p = p
        self.close(self.seen(self.gid), [(590.0, 690.0), (596.0, 676.0), (430.0, 490.0)])
        self.free(p["compounds"][kid])
        self.assertFalse(layoutrun.settle(p))


if __name__ == "__main__":
    unittest.main()
