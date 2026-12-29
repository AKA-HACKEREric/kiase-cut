"""An effect that shows parts of a clip in another place than they are (a flip, a turn, a shake) is given what of the clip lies off
the picture too (render.room_round): a ring turned and flipped came out with bars drawn from the picture's edge. Both renderers."""
import copy
import gc
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTransform  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, fxreach, glrender, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 320, 180
GROUP = {"type": "group"}
FLIP = {"id": "e", "filter": "builtin:mirror", "params": {"flip_x": True}}


def flip(**more):
    return dict(copy.deepcopy(FLIP), **more)


def pixels(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4)[..., :3].astype(np.float64)


class OffPictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "arcs.png")
        im = QImage(W, W, QImage.Format_ARGB32_Premultiplied)      # two arcs, unlike each other when flipped
        im.fill(0)
        p = QPainter(im)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#ffffff"), 16))
        p.drawArc(QRectF(20, 20, W - 40, W - 40), 16 * 10, 16 * 80)
        p.setPen(QPen(QColor("#ff8000"), 16))
        p.drawArc(QRectF(20, 20, W - 40, W - 40), 16 * 200, 16 * 60)
        p.end()
        im.save(cls.path)
        try:
            fx.Engine()
            cls.fx = True
        except Exception:
            cls.fx = False

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        if not self.fx:
            self.skipTest("no OpenGL for filters")

    def arcs(self, **tf):
        c = clip("c", 0, 2 * S)
        c["media"] = {"path": self.path, "width": W, "height": W}
        c["transform"].update(tf)
        return c

    def group(self, inside, **tf):
        g = clip("g", 0, 2 * S, type="group", tracks=[{"id": "gt", "kind": "video", "name": "v", "clips": [inside]}])
        del g["media"]
        g["transform"].update(tf)
        return g

    def view(self, c):
        return {"width": W, "height": H, "fps": 30, "duration_us": 2 * S, "compounds": {},
                "tracks": [{"id": "t0", "kind": "video", "name": "v", "clips": [c]}]}

    def same_as_flipped(self, make, margin=0.0, tol=1.5):
        """The clip make(...) with 鏡像 on it looks as it does with 翻轉 in its transform."""
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            with self.subTest(renderer=type(r).__name__):
                one, other = make(), make()
                one["effects"] = [flip()]
                other["transform"]["flip_h"] = True
                a, b = (pixels(r.render(self.view(c), 0, W, H, margin=margin)) for c in (one, other))
                self.assertFalse(r.errors)
                self.assertGreater(b.max(), 100)
                self.assertLess(np.abs(a - b).mean(), tol)
                self.assertLess((np.abs(a - b).max(axis=2) > 90).mean(), 0.004)

    def test_a_group_turned_and_bigger_than_the_canvas(self):
        for turn in (0.0, 30.0, 60.0):
            with self.subTest(turn=turn):
                self.same_as_flipped(lambda: self.group(self.arcs(scale=2.0), rotation=turn))

    def test_a_group_put_to_one_side(self):
        self.same_as_flipped(lambda: self.group(self.arcs(scale=1.8), x=0.7, y=-0.4, rotation=20.0))

    def test_a_clip_put_to_one_side(self):
        self.same_as_flipped(lambda: self.arcs(scale=1.9, x=0.8, y=0.3))

    def test_the_canvas_drawn_with_a_margin(self):
        self.same_as_flipped(lambda: self.group(self.arcs(scale=2.0), rotation=30.0), margin=0.2)

    def test_a_part_of_the_canvas_is_that_part_of_the_whole(self):
        """The preview zoomed in draws only a part: it is what the export has there."""
        for name in ("mirror", "kaleidoscope"):
            g = self.group(self.arcs(scale=1.6), rotation=30.0)
            g["effects"] = [{"id": "e", "filter": "builtin:" + name, "params": {}}]
            for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
                whole = pixels(r.render(self.view(g), 0, W, H))
                for x, y in ((0, 0), (1, 1)):
                    with self.subTest(name, renderer=type(r).__name__, x=x):
                        part = pixels(r.render(self.view(g), 0, W, H, region=(x / 2, y / 2, (x + 1) / 2, (y + 1) / 2)))
                        there = whole[y * H // 2:(y + 1) * H // 2, x * W // 2:(x + 1) * W // 2]
                        self.assertEqual(part.shape, there.shape)
                        self.assertLess((np.abs(part - there).max(axis=2) > 90).mean(), 0.01)

    def test_more_than_there_is_room_for_comes_and_goes_little_by_little(self):
        """A group that moves off: the room does not go all at once."""
        both = flip(params={"flip_x": True, "flip_y": True})
        was = None
        for i in range(200):
            wt = QTransform().translate(W / 2 + i * 2, H / 2 + i).rotate(10)
            room = render.room_round(GROUP, [both], 0, wt, (W, H), W, H, 1.0) or (0, 0, 0, 0)
            size = (W + room[0] + room[2]) * (H + room[1] + room[3])
            self.assertLessEqual(size, render.ROOM * W * H)
            if was is not None:
                self.assertGreater(size, was * 0.85, i)
            was = size

    MOVES = {"scale": {"factor": [0.5, 0.6]}, "translate": {"offset": [90, -50]}, "transform": {"position": [60, 20], "factor": [0.7, 0.7], "rotation": 25.0},
             "shake": {"amount": 30.0, "rotation": 10.0, "zoom": 1.0}, "blender_lens_distortion": {"distortion": -0.4}, "mirror": {"flip_x": True}}

    def placed(self):
        return {"a clip, bigger": self.arcs(scale=1.6), "a clip, turned": self.arcs(scale=1.6, rotation=30.0),
                "a clip, to one side": self.arcs(scale=1.5, x=0.5, y=0.2), "a group, turned": self.group(self.arcs(scale=1.7), rotation=30.0)}

    def as_with_all_of_it(self, effects, name, limit=0.004):
        """The canvas is what it is with a margin so big that all of the clip is drawn."""
        for where in self.placed():
            for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
                with self.subTest(name, where=where, renderer=type(r).__name__):
                    c = self.placed()[where]
                    c["effects"] = copy.deepcopy(effects)
                    a = pixels(r.render(self.view(c), 9, W, H))
                    b = pixels(r.render(self.view(c), 9, W, H, margin=1.0))[H:2 * H, W:2 * W]
                    self.assertFalse(r.errors)
                    self.assertGreater(b.max(), 100)
                    self.assertLess((np.abs(a - b).max(axis=2) > 60).mean(), limit)

    def test_each_effect_that_moves_the_picture(self):
        for name, params in self.MOVES.items():
            self.as_with_all_of_it([{"id": "e", "filter": "builtin:" + name, "params": params}], name)

    def test_one_after_another(self):
        chain = [{"id": n, "filter": "builtin:" + n, "params": self.MOVES[n]} for n in ("translate", "scale", "mirror")]
        self.as_with_all_of_it(chain, "translate, scale, mirror")

    def test_a_node_graph_that_moves_the_picture(self):
        for ref, params in (("builtin:nodes/transform", {"n.pos_x": 70.0, "n.pos_y": 30.0, "n.zoom": 0.7}),
                            (fxreach.LENS, {"n.distortion": -0.4}), ("builtin:translate", {"n.offset": [80, -40]}), ("builtin:scale", {"n.factor": [0.6, 0.6]})):
            graph = {"nodes": {"input": {"type": "input", "x": 0, "y": 0}, "output": {"type": "output", "x": 9, "y": 0},
                               "n": {"type": "filter", "ref": ref, "x": 5, "y": 0}},
                     "links": [{"from": "input", "to": "n", "socket": "src"}, {"from": "n", "to": "output", "socket": "src"}]}
            self.as_with_all_of_it([{"id": "g", "filter": fx.GRAPH, "graph": graph, "params": params}], ref)

    def test_a_clip_that_fills_the_canvas_shakes_as_before(self):
        """Its last px go on past its edge: nothing empty shows as it shakes, also a little bigger than the canvas, and as a group."""
        im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor("#ffffff"))
        path = os.path.join(self.dir, "white.png")
        im.save(path)
        shake = {"id": "e", "filter": "builtin:shake", "params": {"amount": 40.0, "zoom": 1.0, "rotation": 0.0}}
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            for scale in (1.0, 1.01, 1.13):
                for grouped in (False, True):
                    with self.subTest(renderer=type(r).__name__, scale=scale, grouped=grouped):
                        c = clip("c", 0, 2 * S)
                        c["media"] = {"path": path, "width": W, "height": H}
                        c["transform"]["scale"] = scale
                        c = self.group(c) if grouped else c
                        c["effects"] = [shake]
                        for f in (3, 9, 17):
                            self.assertGreater(pixels(r.render(self.view(c), f, W, H)).min(), 200)

    def white(self, w=W, h=H, **tf):
        path = os.path.join(self.dir, f"white{w}x{h}.png")
        im = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor("#ffffff"))
        im.save(path)
        c = clip("c", 0, 2 * S)
        c["media"] = {"path": path, "width": w, "height": h}
        c["transform"].update(tf)
        return c

    def renderers(self):
        return [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else [])

    def test_nothing_empty_is_shaken_into_view(self):
        """Clips that cover the canvas, turned, rounded, in groups, after another effect: no empty edge at any time."""
        shake = {"id": "e", "filter": "builtin:shake", "params": {"amount": 120.0, "rotation": 20.0, "zoom": 1.05}}
        still = {"id": "s", "filter": "builtin:scale", "params": {}}
        small = self.white(scale=0.5, x=0.9)
        small["id"] = "d"
        uneven = self.group(self.white(), scale=1.1)
        uneven["tracks"].append({"id": "gu", "kind": "video", "name": "v", "clips": [small]})
        cases = {"turned a little": (self.white(scale=1.12, rotation=3.0), [shake]), "turned": (self.white(scale=2.0, rotation=45.0), [shake]),
                 "a group turned": (self.group(self.white(scale=1.62), rotation=20.0), [shake]), "a group, uneven": (uneven, [shake]),
                 "after another": (self.white(scale=1.02), [still, shake]), "after a flip": (self.white(scale=1.02), [flip(), shake]),
                 "round corners": (self.white(scale=1.6, radius_tl=60.0, radius_tr=60.0, radius_br=60.0, radius_bl=60.0), [shake])}
        for r in self.renderers():
            for name, (c, effects) in cases.items():
                c["effects"] = effects
                for f in range(0, 60, 4):
                    with self.subTest(name, renderer=type(r).__name__, f=f):
                        self.assertGreater(pixels(r.render(self.view(c), f, W, H)).min(), 200)

    def test_shaken_brings_in_the_clip_itself(self):
        c = self.white(scale=1.5)
        self.assertIsNotNone(render.room_round(c, [{"id": "e", "filter": "builtin:shake", "params": {}}], 0,
                                               QTransform().translate(W / 2, H / 2).scale(1.5, 1.5), (W, H), W, H, 1.0))

    def test_twice_as_big_and_half_again_fills_the_canvas(self):
        for r in self.renderers():
            for w, h in ((640, 360), (960, 540), (1920, 1080)):
                with self.subTest(renderer=type(r).__name__, w=w):
                    c = self.white(scale=2.0)
                    c["effects"] = [{"id": "e", "filter": "builtin:scale", "params": {"factor": [0.5, 0.5]}}]
                    got = pixels(r.render(self.view(c), 0, w, h))
                    self.assertGreater(min(got[1:-1, 1].min(), got[1:-1, -2].min(), got[1, 1:-1].min(), got[-2, 1:-1].min()), 200)

    def test_a_part_of_the_canvas_with_a_node_graph(self):
        graph = {"nodes": {"input": {"type": "input", "x": 0, "y": 0}, "output": {"type": "output", "x": 9, "y": 0},
                           "n": {"type": "filter", "ref": "builtin:nodes/transform", "x": 5, "y": 0}},
                 "links": [{"from": "input", "to": "n", "socket": "src"}, {"from": "n", "to": "output", "socket": "src"}]}
        c = self.arcs(scale=1.6)
        c["effects"] = [{"id": "g", "filter": fx.GRAPH, "graph": graph, "params": {"n.zoom": 0.6}}]
        for r in self.renderers():
            whole = pixels(r.render(self.view(c), 0, W, H))
            for x, y in ((0, 0), (1, 1), (0, 1)):
                with self.subTest(renderer=type(r).__name__, x=x, y=y):
                    part = pixels(r.render(self.view(c), 0, W, H, region=(x / 2, y / 2, (x + 1) / 2, (y + 1) / 2)))
                    there = whole[y * H // 2:(y + 1) * H // 2, x * W // 2:(x + 1) * W // 2]
                    self.assertLess((np.abs(part - there).max(axis=2) > 90).mean(), 0.01)

    def test_an_effect_mixed_out_is_not_asked(self):
        c = self.white(scale=2.0)
        c["effects"] = [{"id": "e", "filter": "builtin:scale", "params": {"factor": "?"}, "mix": 0}]
        for r in self.renderers():
            self.assertGreater(pixels(r.render(self.view(c), 0, W, H)).min(), 200)
            self.assertFalse(r.errors)

    def test_an_effect_inside_keeps_its_frame(self):
        """What a clip in the group is drawn with does not change with the room its group is given."""
        def make():
            inside = self.arcs(scale=2.0)
            inside["effects"] = [{"id": "v", "filter": "builtin:vignette", "params": {}}]
            return self.group(inside, rotation=30.0)
        self.same_as_flipped(make)

    def test_a_very_wide_clip_is_still_there(self):
        """More room than a texture can have: the clip is drawn, as without."""
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            for x in (0.0, 20.0):
                with self.subTest(renderer=type(r).__name__, x=x):
                    c = self.arcs(scale=1.0, scale_y=1.0, x=x)
                    c["transform"]["scale"] = 90.0
                    c["effects"] = [flip()]
                    r.render(self.view(c), 0, W, H)
                    self.assertFalse(r.errors)

    def test_what_was_dropped_is_freed_past_what_was_released(self):
        """fx.sweep went no further than the first object already released: the rest stayed on the card, more with each frame."""
        ctx = fx.Engine().ctx
        if not hasattr(ctx, "objects"):
            self.skipTest("not moderngl")
        with ctx:
            fx.sweep(ctx)
            for released in (True, False, False):
                tex = ctx.texture((8, 8), 4)
                if released:
                    tex.release()
                del tex
            gc.collect()
            self.assertGreaterEqual(len(ctx.objects), 2)
            fx.sweep(ctx)
            self.assertEqual(len(ctx.objects), 0)

    def test_after_a_node_graph(self):
        """A node graph before the flip works on the bigger picture the same."""
        graph = {"nodes": {"input": {"type": "input", "x": 0, "y": 0}, "output": {"type": "output", "x": 9, "y": 0},
                           "n": {"type": "filter", "ref": "builtin:mirror", "x": 5, "y": 0}},
                 "links": [{"from": "input", "to": "n", "socket": "src"}, {"from": "n", "to": "output", "socket": "src"}]}
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            with self.subTest(renderer=type(r).__name__):
                one, other = (self.group(self.arcs(scale=2.0), rotation=30.0) for _ in range(2))
                one["effects"] = [{"id": "g", "filter": fx.GRAPH, "graph": copy.deepcopy(graph), "params": {"n.flip_x": True}}]
                other["effects"] = [flip()]
                a, b = (pixels(r.render(self.view(c), 0, W, H)) for c in (one, other))
                self.assertFalse(r.errors)
                self.assertLess(np.abs(a - b).mean(), 0.5)


class RoomTests(unittest.TestCase):
    def middle(self, turn=0.0, scale=1.0, w=W, h=H):
        return QTransform().translate(w / 2, h / 2).rotate(turn).scale(scale, scale)

    def test_none_when_there_is_nothing_to_bring_in(self):
        blur = {"id": "b", "filter": "builtin:blur", "params": {}}
        whole = (W, H)
        for name, effects, wt, group in (("as big as the picture", [flip()], self.middle(), True),
                                         ("smaller than it", [flip()], self.middle(30, 0.4), False),
                                         ("switched off", [flip(disabled=True)], self.middle(30), True),
                                         ("an effect that stays in place", [blur], self.middle(30), True)):
            with self.subTest(name):
                self.assertIsNone(render.room_round({"type": "group" if group else "image"}, effects, 0, wt, whole, W, H, 1.0))

    def test_the_picture_has_a_limit(self):
        for turn, scale, x in ((30, 1, 0), (45, 1, 0), (10, 12, 0), (0, 60, 20)):
            for w, h in ((320, 180), (3840, 2160), (7680, 4320)):
                with self.subTest(turn=turn, scale=scale, x=x, w=w):
                    wt = self.middle(turn, scale, w, h) * QTransform.fromTranslate(x * w, 0)
                    room = render.room_round(GROUP, [flip()], 0, wt, (w, h), w, h, 1.0)
                    if room:
                        W2, H2 = w + room[0] + room[2], h + room[1] + room[3]
                        self.assertLessEqual(W2 * H2, min(render.ROOM * w * h, render.ROOM_PX))
                        self.assertLessEqual(max(W2, H2), render.ROOM_SIDE)

    def test_the_same_part_of_the_clip_at_any_size_of_the_picture(self):
        """The preview and an export four times its size bring in as much."""
        small, big = (render.room_round(GROUP, [flip()], 0, self.middle(35, 1.5, w, h), (w, h), w, h, 1.0) for w, h in ((960, 540), (3840, 2160)))
        self.assertTrue(small and big)
        for a, b in zip(small, big):
            self.assertAlmostEqual(a * 4, b, delta=2 * 2160 / render.ROOM_STEPS)

    def test_a_picture_longer_than_the_limit_itself(self):
        """It has no room across; what it needs up and down it still gets."""
        for w, h in ((9000, 500), (500, 9000)):
            with self.subTest(w=w):
                self.assertIsNone(render.room_round(GROUP, [flip()], 0, self.middle(w=w, h=h), (w, h), w, h, 1.0))
                room = render.room_round(GROUP, [flip(params={"flip_x": w < h, "flip_y": w > h})], 0,
                                         self.middle(w=w, h=h) * QTransform.fromTranslate(60 * (w < h), 60 * (w > h)), (w, h), w, h, 1.0)
                self.assertGreater(sum(room), 0)

    def test_only_the_way_it_is_flipped(self):
        wt = self.middle(0) * QTransform.fromTranslate(60, 30)
        across = render.room_round(GROUP, [flip()], 0, wt, (W, H), W, H, 1.0)
        down = render.room_round(GROUP, [flip(params={"flip_x": False, "flip_y": True})], 0, wt, (W, H), W, H, 1.0)
        self.assertEqual((across[1], across[3], down[0], down[2]), (0, 0, 0, 0))
        self.assertIsNone(render.room_round(GROUP, [flip(params={"flip_x": False})], 0, wt, (W, H), W, H, 1.0))


if __name__ == "__main__":
    unittest.main()
