"""隨機切片 and 沿線移動碎片 (slices.py): the sizes of the pieces, that nothing shows until they move, which of them a line or a picture moves
and where to, and both as nodes of a graph."""
import copy
import math
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QTransform  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, glrender, render, slices, vector  # noqa: E402
from kiasecut import nodegraph as ng  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 640, 360


def rect(w, h, fill=(1.0, 0.5, 0.2, 1.0), **kw):
    p = QPainterPath()
    p.addRect(QRectF(-w / 2, -h / 2, w, h))
    return vector.Layer(p, fill, **kw)


def line(*pts):
    p = QPainterPath(QPointF(*pts[0]))
    for q in pts[1:]:
        p.lineTo(QPointF(*q))
    return vector.Layer(p, None, (1.0, 1.0, 1.0, 1.0), 4.0)


def painted(w, h, draw):
    """The w x h rectangle filled with a picture draw(painter) makes."""
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    draw(p)
    p.end()
    b = QBrush(img)
    b.setTransform(QTransform().translate(-w / 2, -h / 2))
    return rect(w, h, b)


def pixels(img):
    img = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4).astype(int)


class CuttingTests(unittest.TestCase):
    def test_choices_are_the_same_on_both_sides(self):
        self.assertEqual((ng.SLICE_CUTS, ng.CARRY_WAYS), (slices.CUTS, slices.WAYS))

    def test_every_cell_is_between_the_smallest_and_the_biggest(self):
        for how in slices.CUTS:
            slack = 0.16 if how == slices.CUTS[2] else 0.02
            for density in (0, 40, 100):
                for lo, hi in ((20, 60), (40, 160), (90, 100)):
                    for seed in range(4):
                        with self.subTest(how=how, density=density, lo=lo, hi=hi, seed=seed):
                            sizes = [math.sqrt(slices._area(c)) for c in slices.cells(600, 400, how, density, lo, hi, seed)]
                            top = max(hi, lo * 1.5)                     # (less apart than that, not every one can be cut)
                            self.assertGreaterEqual(min(sizes), lo * (1 - slack))
                            self.assertLessEqual(max(sizes), max(top, lo * 1.5 * 1.35 if how == slices.CUTS[2] else 0) * (1 + slack))

    def test_density_makes_more_of_them_and_the_seed_others(self):
        for how in slices.CUTS:
            few, many = (len(slices.cells(600, 400, how, d, 30, 200, 1)) for d in (0, 100))
            self.assertGreater(many, few * 3, how)
            one, two, again = (slices.cells(600, 400, how, 50, 30, 200, s) for s in (1, 2, 1))
            self.assertEqual([c.tolist() for c in one], [c.tolist() for c in again])
            self.assertNotEqual([c.tolist() for c in one], [c.tolist() for c in two])

    def test_the_pieces_are_all_of_it_and_only_once(self):
        ring = QPainterPath()
        ring.addEllipse(QRectF(-150, -100, 300, 200))
        ring.addEllipse(QRectF(-60, -40, 120, 80))
        for how in slices.CUTS:
            parts = slices.sliced([vector.Layer(ring, (1.0, 1.0, 1.0, 1.0))], how, 70, 15, 60, 2)
            self.assertGreater(len(parts), 20)
            area = sum(vector.measure([p], "area") for p in parts)
            self.assertAlmostEqual(area / (math.pi * (150 * 100 - 60 * 40)), 1.0, delta=0.004)

    def test_nothing_shows_until_a_piece_moves(self):
        shapes = {"a colour": rect(400, 220), "see-through": rect(400, 220, (1.0, 0.5, 0.2, 0.5)),
                  "with an outline": rect(400, 220, stroke=(0.0, 0.0, 1.0, 1.0), width=12.0),
                  "a picture": painted(400, 220, lambda p: p.fillRect(100, 40, 90, 120, QColor("#88cc44")))}
        for name, lay in shapes.items():
            for how in slices.CUTS:
                with self.subTest(name, how=how):
                    parts = slices.sliced([lay], how, 60, 20, 80, 1)
                    self.assertGreater(len(parts), 20)
                    self.assertLessEqual(np.abs(pixels(vector.render([lay], W, H)) - pixels(vector.render(parts, W, H))).max(), 1)
                    turned = QTransform().translate(30, 10).rotate(20)      # (all of them moved alike: still no cuts)
                    a, b = vector.render([lay.mapped(turned)], W, H), vector.render([p.mapped(turned) for p in parts], W, H)
                    self.assertLess((np.abs(pixels(a) - pixels(b)).max(axis=2) > 3).mean(), 0.002)     # (a picture's own edges are smoother now)

    def test_what_lies_on_top_stays_there(self):
        """Shapes over each other, also see-through ones and an outline over its fill: cut and not moved, or only some moved."""
        blue, bar = rect(300, 200, (0.0, 0.0, 1.0, 1.0)), rect(420, 60, (1.0, 1.0, 0.0, 1.0)).mapped(QTransform.fromTranslate(0, -60))
        thin = rect(300, 200, (0.0, 0.0, 1.0, 0.5), stroke=(1.0, 0.0, 0.0, 0.5), width=30.0)
        for name, shapes in (("two", [blue, bar]), ("see-through", [thin, rect(200, 260, (0.0, 1.0, 0.0, 0.5))]), ("one", [thin])):
            want = pixels(vector.render(shapes, W, H))
            for how in slices.CUTS:
                for seed in range(12):
                    with self.subTest(name, how=how, seed=seed):
                        parts = slices.sliced(shapes, how, 30, 40, 200, seed)
                        self.assertLessEqual(np.abs(pixels(vector.render(parts, W, H)) - want).max(), 1)
                        out = slices.moved(parts, [line((290, -300), (290, 300))], distance=9, width=20, soft=0)
                        self.assertLessEqual(np.abs(pixels(vector.render(out, W, H)) - want)[:, 150:450].max(), 6)

    def test_the_same_pieces_twice_are_there_twice(self):
        parts = slices.sliced([rect(400, 220, (1.0, 0.0, 0.0, 0.5))], slices.CUTS[0], 60, 20, 80, 1)
        mid = (H // 2, W // 2)
        self.assertAlmostEqual(pixels(vector.render(parts + parts, W, H))[mid][3], 191, delta=2)
        half = parts[:len(parts) // 2]
        got = pixels(vector.render(half + half, W, H))[..., 3]
        self.assertAlmostEqual((got > 0).sum() / (pixels(vector.render(half, W, H))[..., 3] > 0).sum(), 1.0, delta=0.01)

    def test_the_same_cut_has_the_same_signature(self):
        a, b, c = (slices.sliced([rect(400, 220)], slices.CUTS[0], 60, 20, 80, s) for s in (1, 1, 2))
        self.assertEqual(vector.signature(a), vector.signature(b))
        self.assertNotEqual(vector.signature(a), vector.signature(c))

    def test_those_that_stay_have_no_cuts_between_them(self):
        parts = slices.sliced([rect(400, 220)], slices.CUTS[0], 60, 20, 80, 1)
        out = slices.moved(parts, [line((190, -200), (190, 200))], slices.WAYS[1], angle=0, distance=300, width=40, soft=0)
        got = pixels(vector.render(out, W, H))[80:280, 125:350]         # (left of the line, inside the rectangle)
        self.assertGreaterEqual(got[..., 3].min(), 250)

    def test_a_moving_shape_is_cut_the_same(self):
        for how in slices.CUTS:
            a = slices.sliced([rect(300, 200)], how, 50, 30, 90, 4)
            b = slices.sliced([rect(300, 200).mapped(QTransform.fromTranslate(57.0, -31.0))], how, 50, 30, 90, 4)
            self.assertEqual(len(a), len(b))
            for p, q in zip(a, b):
                self.assertAlmostEqual(p.piece.centre.x() + 57.0, q.piece.centre.x(), places=2)

    def test_empty_huge_and_odd_input(self):
        self.assertEqual(slices.sliced([], slices.CUTS[0]), [])
        self.assertEqual(slices.sliced([vector.Layer(QPainterPath(), (1, 1, 1, 1))]), [])
        for how in slices.CUTS:
            self.assertLessEqual(len(slices.cells(8000, 4000, how, 100, 1, 2)), slices.MOST * 1.5)
            self.assertGreaterEqual(len(slices.cells(50, 50, how, 0, 500, 100)), 1)      # (the smallest above the biggest)


class MovingTests(unittest.TestCase):
    def parts(self, **kw):
        return slices.sliced([rect(400, 220)], slices.CUTS[0], 60, 20, 60, 1)

    def shift(self, before, after):
        """{cell: how far its middle went}"""
        at = {p.piece.cell: p.piece.centre for p in before}
        return {p.piece.cell: (p.piece.centre.x() - at[p.piece.cell].x(), p.piece.centre.y() - at[p.piece.cell].y(), at[p.piece.cell]) for p in after}

    def test_only_those_the_line_covers(self):
        parts = self.parts()
        for way in slices.WAYS:
            got = self.shift(parts, slices.moved(parts, [line((0, -200), (0, 200))], way, 0, 50, width=120, soft=0))
            self.assertEqual(len(got), len(parts))
            for dx, dy, c in got.values():
                moved = math.hypot(dx, dy) > 1e-6
                if abs(abs(c.x()) - 60) > 1:
                    self.assertEqual(moved, abs(c.x()) < 60, way)

    def test_which_way_they_go(self):
        parts, down = self.parts(), [line((0, -200), (0, 200))]
        near = lambda way, **kw: [(dx, dy, c) for dx, dy, c in self.shift(parts, slices.moved(parts, down, way, width=120, soft=0, **kw)).values() if 1 < abs(c.x()) < 59]
        for dx, dy, _c in near(slices.WAYS[0], distance=50):
            self.assertAlmostEqual(dx, 0, places=4)
            self.assertAlmostEqual(dy, 50, places=4)
        for dx, dy, _c in near(slices.WAYS[1], angle=180, distance=50):
            self.assertAlmostEqual(dx, -50, places=4)
            self.assertAlmostEqual(dy, 0, places=4)
        for dx, _dy, c in near(slices.WAYS[2], distance=50):
            self.assertAlmostEqual(dx, math.copysign(50, c.x()), places=4)
        for dx, _dy, c in near(slices.WAYS[3], distance=1000):         # (onto the line and no further)
            self.assertAlmostEqual(c.x() + dx, 0, places=4)

    def test_along_a_bend_and_past_the_end(self):
        parts = [p for p in self.parts() if abs(p.piece.centre.x() + 100) < 30 and abs(p.piece.centre.y()) < 30]
        self.assertTrue(parts)
        bend = [line((-300, 0), (0, 0), (0, 300))]
        for follow in (True, False):
            for dx, dy, c in self.shift(parts, slices.moved(parts, bend, distance=200, width=400, soft=0, follow=follow)).values():
                self.assertAlmostEqual(c.x() + dx, -c.y(), places=3)               # (as far left of the line as it was, round the corner)
                self.assertAlmostEqual(c.y() + dy, 200 + c.x(), places=3)
        for dx, dy, c in self.shift(parts, slices.moved(parts, bend, distance=1000, width=400, soft=0)).values():
            self.assertAlmostEqual(c.y() + dy, 1000 + c.x(), places=3)             # (the line ends at 300: straight on)

    def test_soft_edge_and_progress(self):
        parts, down = self.parts(), [line((0, -200), (0, 200))]
        got = self.shift(parts, slices.moved(parts, down, distance=100, width=300, soft=100))
        far = sorted((abs(c.x()), dy) for _dx, dy, c in got.values())
        self.assertGreater(far[0][1], 90)
        self.assertTrue(all(a[1] >= b[1] - 1e-6 for a, b in zip(far, far[1:])))
        half = self.shift(parts, slices.moved(parts, down, distance=100, width=300, soft=0, progress=50))
        self.assertAlmostEqual(max(dy for _dx, dy, _c in half.values()), 50, places=4)
        self.assertEqual(slices.moved(parts, down, distance=100, progress=0), parts)

    def test_turn_scale_and_fade_only_what_moves(self):
        parts, down = self.parts(), [line((0, -200), (0, 200))]
        out = slices.moved(parts, down, distance=0, width=100, soft=0, turn=90, scale=50, opacity=20)
        for p in out:
            c = p.piece.centre
            if abs(c.x()) < 49:
                self.assertAlmostEqual(p.fill[3] * p.alpha, 0.2, places=6)
                self.assertAlmostEqual(math.sqrt(abs(p.piece.tf.determinant())), 0.5, places=6)
            elif abs(c.x()) > 51:
                self.assertEqual(p.alpha, 1.0)
        self.assertLess(len(slices.moved(parts, down, width=100, soft=0, opacity=0)), len(parts))

    def test_what_is_faded_stays_so_in_the_nodes_after_it(self):
        full = lambda layers: pixels(vector.render(layers, W, H))[..., 3].sum()
        for lay in (rect(400, 220), painted(400, 220, lambda p: p.fillRect(0, 0, 400, 220, QColor("#88cc44")))):
            parts = slices.sliced([lay], slices.CUTS[0], 60, 20, 60, 1)
            out = slices.moved(parts, [line((0, -200), (0, 200))], distance=0, width=2000, soft=0, opacity=10)
            was = full(out)
            for name, made in (("設定外觀", vector.appearance(out, width=0.0)), ("虛線外框", vector.dashed(out, keep_fill=True, width=0.01)),
                               ("形狀補間", vector.morphed(out, out, 50)), ("隨機分組", vector.randomized(out, vector.SPLITS[0], 1, (3, 3), 5, 0, 100, 0, 0)),
                               ("旋轉", vector.rotated(out, 10)), ("雜訊位移", vector.noised(out, 1, 80))):
                self.assertLess(full(made), was * 1.6, name)

    def test_a_new_colour_shows_no_cuts(self):
        parts = slices.sliced([rect(400, 220)], slices.CUTS[0], 60, 20, 60, 1)
        got = pixels(vector.render(vector.appearance(parts, fill=(0.0, 0.0, 1.0, 1.0)), W, H))
        self.assertEqual(np.abs(got - pixels(vector.render([rect(400, 220, (0.0, 0.0, 1.0, 1.0))], W, H))).max(), 0)

    def test_a_picture_moves_the_bright_part_one_way(self):
        parts = self.parts()
        mask = painted(400, 220, lambda p: (p.fillRect(200, 0, 100, 220, QColor("#808080")), p.fillRect(300, 0, 100, 220, QColor("#ffffff"))))
        got = self.shift(parts, slices.moved(parts, [mask], slices.WAYS[0], 90, 100))            # (way along the line: there is none)
        for dx, dy, c in got.values():
            if min(abs(c.x() - x) for x in (0, 100, 200)) > 2 and abs(c.x()) < 198:
                want = 0 if c.x() < 0 else 50 if c.x() < 100 else 100
                self.assertAlmostEqual(dy, want, delta=1.0)
                self.assertAlmostEqual(dx, 0, places=4)

    def test_fill_and_outline_of_a_piece_stay_together(self):
        parts = slices.sliced([rect(400, 220, stroke=(0.0, 0.0, 1.0, 1.0), width=20.0)], slices.CUTS[0], 60, 20, 60, 1)
        out = slices.moved(parts, [line((0, -200), (0, 200))], slices.WAYS[2], distance=50, turn=30, uneven=80, width=300)
        by = {}
        for p in out:
            by.setdefault(p.piece.cell, set()).add(p.piece.key()[1:])
        self.assertGreater(len(out), len(by))
        self.assertTrue(all(len(v) == 1 for v in by.values()))

    def test_shapes_that_were_not_cut(self):
        shapes = [rect(20, 20).mapped(QTransform.fromTranslate(x, 0)) for x in (-100, 0, 100)]
        out = slices.moved(shapes, [line((0, -200), (0, 200))], distance=50, width=60, soft=0)
        self.assertEqual(sorted(round(l.path.boundingRect().center().y()) for l in out), [0, 0, 50])
        self.assertEqual(slices.moved(shapes, []), shapes)


class NodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.pic = os.path.join(cls.dir, "p.png")
        im = QImage(320, 180, QImage.Format_RGB32)
        im.fill(QColor("#ffffff"))
        im.save(cls.pic)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def project(self, **carry):
        """A picture clip whose graph shows a picture node cut and moved along a line: (view, effect, the carry node)."""
        c = clip("c1", 0, 4 * S)
        c["media"] = {"path": self.pic, "width": 320, "height": 180}
        p = {"width": W, "height": H, "fps": 30, "duration_us": 4 * S, "compounds": {}, "tracks": [{"id": "t0", "kind": "video", "name": "v", "clips": [c]}]}
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        add = lambda d: edit.add_graph_node(p, "c1", eff["id"], d)
        pic = add({"type": "source", "kind": "image"})
        eff["sources"][pic].update(image=self.pic, img_w=320, img_h=180, cx=0.0, cy=0.0, w=0.8, h=0.8)
        cut, go, ln = (add({"type": "source", "kind": "vector", "op": op}) for op in ("slice", "carry", "line"))
        eff["params"][ng.param_key(ln, "angle")] = 90.0
        for k, v in carry.items():
            eff["params"][ng.param_key(go, k)] = v
        socks = ng.vecop_sockets(eff["graph"]["nodes"][go])
        for a, b, s in ((pic, cut, "v1"), (cut, go, socks[0]), (ln, go, socks[1])):
            edit.connect_graph(p, "c1", eff["id"], a, b, s)
        out = next(n for n, d in eff["graph"]["nodes"].items() if d["type"] == ng.OUTPUT)
        edit.connect_graph(p, "c1", eff["id"], go, out, "src")
        self.assertEqual(ng.validate.errors(eff["graph"]), [])
        return p, eff, go

    def test_both_renderers_draw_the_picture_opened(self):
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            with self.subTest(type(r).__name__):
                if r.__class__ is render.Renderer and r.engine() is None:
                    self.skipTest("no OpenGL for effects")
                still = pixels(r.render(self.project(progress=0.0)[0], 0, W, H))
                gone = pixels(r.render(self.project(way=slices.WAYS[2], distance=80.0, soft=0.0, width=160.0)[0], 0, W, H))
                self.assertFalse(r.errors)
                mid = (slice(100, 260), slice(W // 2 - 20, W // 2 + 20))
                self.assertGreater(still[mid][..., 0].min(), 250)
                self.assertLess(gone[mid][..., 0].mean(), 40)

    def taken(self, before=(), tf=None, pic=None, view=(W, H), **carry):
        """A picture clip whose own picture (輸入), through the filters `before`, is cut and moved along a line."""
        c = clip("c1", 0, 4 * S)
        im = QImage(pic or self.pic)
        c["media"] = {"path": pic or self.pic, "width": im.width(), "height": im.height()}
        c["transform"].update(tf or {})
        p = {"width": view[0], "height": view[1], "fps": 30, "duration_us": 4 * S, "compounds": {}, "tracks": [{"id": "t0", "kind": "video", "name": "v", "clips": [c]}]}
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        g = eff["graph"]
        add = lambda d: edit.add_graph_node(p, "c1", eff["id"], d)
        last = next(n for n, d in g["nodes"].items() if d["type"] == ng.INPUT)
        for ref in before:
            f = add({"type": "filter", "ref": ref})
            edit.connect_graph(p, "c1", eff["id"], last, f, "src")
            last = f
        cut, go, ln = (add({"type": "source", "kind": "vector", "op": op}) for op in ("slice", "carry", "line"))
        eff["params"][ng.param_key(ln, "angle")] = 90.0
        for k, v in carry.items():
            eff["params"][ng.param_key(go, k)] = v
        socks = ng.vecop_sockets(g["nodes"][go])
        out = next(n for n, d in g["nodes"].items() if d["type"] == ng.OUTPUT)
        for a, b, s in ((last, cut, "v1"), (cut, go, socks[0]), (ln, go, socks[1]), (go, out, "src")):
            edit.connect_graph(p, "c1", eff["id"], a, b, s)
        self.assertEqual(ng.validate.errors(g), [])
        return p, eff, (cut, go, last, socks)

    def lopsided(self):
        path = os.path.join(self.dir, "lop.png")
        im = QImage(W, H, QImage.Format_RGB32)
        im.fill(QColor("#203040"))
        p = QPainter(im)
        p.fillRect(40, 30, 200, 60, QColor("#ff2020"))
        p.fillRect(420, 250, 160, 80, QColor("#20ff20"))
        p.end()
        im.save(path)
        return path

    def renderers(self):
        r = render.Renderer()
        return ([r] if r.engine() is not None else []) + ([glrender.GLRenderer()] if HAVE_GL else [])

    def test_the_clip_itself_is_cut_and_looks_the_same_until_it_moves(self):
        pic = self.lopsided()
        for tf in ({}, {"scale": 0.6, "x": 0.3, "y": -0.2}, {"scale": 1.7, "x": 0.4}, {"scale": 0.8, "rotation": 30.0}):
            for r in self.renderers():
                with self.subTest(type(r).__name__, tf=tf):
                    p = self.taken(tf=tf, pic=pic, progress=0.0)[0]
                    got = pixels(r.render(p, 0, W, H))
                    self.assertFalse(r.errors)
                    p["tracks"][0]["clips"][0]["effects"] = []
                    want = pixels(r.render(p, 0, W, H))
                    off = np.abs(got - want).max(axis=2)
                    self.assertLess((off > 40).mean(), 0.0 if not tf else 0.02) if tf else self.assertLessEqual(off.max(), 1)

    def test_the_clip_itself_opens(self):
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                got = pixels(r.render(self.taken(way=slices.WAYS[2], distance=80.0, soft=0.0, width=160.0)[0], 0, W, H))
                self.assertLess(got[100:260, W // 2 - 20:W // 2 + 20, 0].mean(), 40)
                self.assertGreater(got[100:260, 20:60, 0].min(), 250)

    def test_after_other_nodes(self):
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                got = pixels(r.render(self.taken(before=("builtin:invert",), progress=0.0)[0], 0, W, H))
                self.assertFalse(r.errors)
                self.assertLess(got[..., :3].max(), 5)                    # (white, turned black before it was cut)

    def test_a_picture_made_in_the_graph_says_which_move(self):
        pic = self.lopsided()
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                p, eff, (cut, go, last, socks) = self.taken(pic=pic, distance=500.0, angle=0.0)
                eff["params"].update({ng.param_key(cut, "smallest"): 8.0, ng.param_key(cut, "biggest"): 20.0})
                edit.connect_graph(p, "c1", eff["id"], last, go, socks[1])
                got = pixels(r.render(p, 0, W, H))
                self.assertFalse(r.errors)
                self.assertLess((got[270:310, 470:530, 1] > 200).mean(), 0.2)      # (the bright green went)
                self.assertGreater((got[150:200, 20:200, 3] > 200).mean(), 0.9)

    def test_a_clip_partly_off_the_canvas_is_cut_whole(self):
        """The cuts are the clip's own: moving it does not cut it anew, and what is brought in from off the canvas is there."""
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                p = self.taken(tf={"x": 1.0}, way=slices.WAYS[1], angle=180.0, distance=200.0, width=5000.0, soft=0.0)[0]
                got = pixels(r.render(p, 0, W, H))
                self.assertGreater(got[100:260, 330:600, 0].mean(), 200)

    def test_the_same_clip_is_read_back_once_and_others_each_time(self):
        if not HAVE_GL:
            self.skipTest("no OpenGL")
        p, run = self.taken()[0], sys.modules["kiasecut.nodegraph.evaluate"]
        r = glrender.GLRenderer()
        r.render(p, 0, W, H)
        with mock.patch.object(run, "read_rgba8", side_effect=run.read_rgba8) as read, \
                mock.patch.object(vector, "render", side_effect=vector.render) as drawn:
            for f in range(1, 5):
                r.render(p, f, W, H)
        self.assertEqual((read.call_count, drawn.call_count), (0, 0))
        self.assertEqual(r.pics, {})

    def test_in_and_before_a_loop(self):
        """A 迴圈區域 that the slices go round in, or that cuts them itself, is drawn from the picture too."""
        pic = self.lopsided()
        for inside in (False, True):
            for r in self.renderers():
                with self.subTest(type(r).__name__, inside=inside):
                    p, eff, (cut, go, last, socks) = self.taken(pic=pic, progress=0.0)
                    g = eff["graph"]
                    out = next(n for n, d in g["nodes"].items() if d["type"] == ng.OUTPUT)
                    start = edit.add_graph_node(p, "c1", eff["id"], {"type": "filter", "ref": ng.LOOP_IN})
                    end = next(n for n, d in g["nodes"].items() if d.get("ref") == ng.LOOP_OUT)
                    if inside:
                        ways = ((last, start), (start, cut, "v1"), (cut, end), (end, out))
                    else:
                        still = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "move"})
                        eff["params"].update({ng.param_key(still, "offset"): [0.0, 0.0]})
                        ways = ((last, cut, "v1"), (cut, start), (start, still, "v1"), (still, end), (end, out))
                    for a, b, *s in ways:
                        edit.connect_graph(p, "c1", eff["id"], a, b, s[0] if s else "src")
                    self.assertEqual(ng.validate.errors(g), [])
                    got = pixels(r.render(p, 0, W, H))
                    self.assertFalse(r.errors)
                    p["tracks"][0]["clips"][0]["effects"] = []
                    self.assertLessEqual(np.abs(got - pixels(r.render(p, 0, W, H))).max(), 1)

    def test_a_missing_picture_is_said(self):
        from kiasecut import render
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                p = self.taken()[0]
                with mock.patch.object(render.PicturesTaken, "give", lambda *a, **k: None):
                    r.render(p, 0, W, H)
                self.assertTrue(any("隨機切片" in e or "Random Slices" in e for e in r.errors), r.errors)
                self.assertIsNone(r.taking)
                r = type(r)()
                r.render(p, 0, W, H)
                self.assertEqual(r.errors, [])
                self.assertIsNone(r.taking)

    def test_outlines_are_worked_out_once_a_frame(self):
        """Path nodes that take no picture of the graph: asking whether they changed and drawing them is one and the same work."""
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                p, eff, (cut, go, last, socks) = self.taken()
                g = eff["graph"]
                ln = next(n for n, d in g["nodes"].items() if d.get("op") == "line")
                edit.connect_graph(p, "c1", eff["id"], ln, cut, "v1")
                self.assertFalse(ng.cuts_picture(g))
                with mock.patch.object(r, "_vector_source", side_effect=r._vector_source) as worked:
                    r.render(p, 0, W, H)
                self.assertEqual(worked.call_count, 1)

    def test_measuring_a_cut_picture_is_no_error(self):
        for r in self.renderers():
            with self.subTest(type(r).__name__):
                p, eff, (cut, go, last, socks) = self.taken()
                g = eff["graph"]
                out = next(n for n, d in g["nodes"].items() if d["type"] == ng.OUTPUT)
                ln = next(n for n, d in g["nodes"].items() if d.get("op") == "line")
                m, turn = (edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": op}) for op in ("measure", "rotate"))
                for a, b, s in ((cut, m, "v1"), (ln, turn, "v1"), (m, turn, ng.PARAM + "angle"), (turn, out, "src")):
                    edit.connect_graph(p, "c1", eff["id"], a, b, s)
                self.assertEqual(ng.validate.errors(g), [])
                r.render(p, 0, W, H)
                self.assertEqual(r.errors, [])

    def test_many_clips_that_stand_still_are_kept(self):
        if not HAVE_GL:
            self.skipTest("no OpenGL")
        p, run = self.taken()[0], sys.modules["kiasecut.nodegraph.evaluate"]
        clips = p["tracks"][0]["clips"]
        p["tracks"] = []
        for i in range(9):
            c = copy.deepcopy(clips[0])
            c["id"], c["effects"][0]["id"] = f"c{i}", f"e{i}"
            c["transform"].update(scale=0.2, x=-0.8 + i * 0.2)
            p["tracks"].append({"id": f"t{i}", "kind": "video", "name": "v", "clips": [c]})
        r = glrender.GLRenderer()
        r.render(p, 0, W, H)
        with mock.patch.object(run, "read_rgba8", side_effect=run.read_rgba8) as read:
            r.render(p, 1, W, H)
        self.assertEqual(read.call_count, 0)

    def test_path_nodes_in_a_row_are_drawn_as_one_picture(self):
        for r in self.renderers():
            with self.subTest(type(r).__name__), mock.patch.object(vector, "render", side_effect=vector.render) as drawn:
                r.render(self.project()[0], 0, W, H)
                self.assertEqual(drawn.call_count, 1)

    def test_a_frame_that_stays_the_same_is_drawn_once(self):
        view = self.project()[0]
        r = glrender.GLRenderer() if HAVE_GL else render.Renderer()
        r.render(view, 0, W, H)
        with mock.patch.object(vector, "render", side_effect=vector.render) as drawn:
            for f in range(1, 6):
                r.render(view, f, W, H)
        self.assertEqual(drawn.call_count, 0)

    def test_a_range_whose_file_is_gone_moves_nothing(self):
        p, eff, go = self.project(distance=100.0)
        g = eff["graph"]
        pic = next(n for n, d in g["nodes"].items() if d.get("kind") == "image")
        gone = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "image"})
        eff["sources"][gone].update(eff["sources"][pic], image=os.path.join(self.dir, "gone.png"))
        edit.connect_graph(p, "c1", eff["id"], gone, go, ng.vecop_sockets(g["nodes"][go])[1])
        out = render.Renderer().vector_layers(eff, g, go, 0, (W, H), 30)
        self.assertTrue(out)
        self.assertTrue(all(l.piece.tf.isIdentity() for l in out))

    def test_a_line_is_taken_and_a_number_is_not(self):
        p, eff, go = self.project()
        self.assertEqual([lab for s, lab in ng.sockets(eff["graph"]["nodes"][go]) if not s.startswith(ng.PARAM)], ["碎片", "線或圖片"])
        q = copy.deepcopy(p)
        r = render.Renderer()
        self.assertGreater(len(r.vector_layers(q["tracks"][0]["clips"][0]["effects"][0], eff["graph"], go, 0, (W, H), 30)), 5)


if __name__ == "__main__":
    unittest.main()
