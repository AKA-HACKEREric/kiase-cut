"""自動排版 in KiaseCut (kiasecut/layoutrun.py): a group laid out by how big its layers are by themselves - stored at each edit
while nothing in it changes with time, worked out for the frame drawn when something does (a clock, a size with keyframes, layers
that come and go): the frame alone says where everything is."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])

from kiasecut import assets, autolayout, canvasgeo, components, edit, layoutrun, library, project, render, renderexport, stillspans, textnodes  # noqa: E402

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

    def test_an_edit_makes_its_canvas_as_big_as_its_layers(self):
        c, back, tx = self.make()
        wide = c["compound"]["width"]
        seen = canvasgeo.Box(c, W, H, 0).w
        self.assertAlmostEqual(seen, wide, delta=1.0)           # (shown as big as its layers are)
        self.do(lambda root: edit.find(root, c["id"])[1]["compound"]["auto_layout"].update(pad=[10, 60, 10, 60]))
        c = edit.find(self.p, c["id"])[1]
        self.assertEqual(c["compound"]["width"], wide + 80)
        self.assertAlmostEqual(canvasgeo.Box(c, W, H, 0).w, seen + 80, delta=1.0)


if __name__ == "__main__":
    unittest.main()
