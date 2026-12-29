"""路徑節點: 修剪路徑 (a stretch of every outline) and 沿路徑取點 (points spaced along it) - the geometry in vector.py, and the nodes that
take their numbers (nodegraph, render.vector_layers)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QPainterPath, QTransform  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import dashes, edit, fx, nodegraph as ng, render, vector  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def line(x0, x1):
    p = QPainterPath()
    p.moveTo(x0, 0)
    p.lineTo(x1, 0)
    return vector.Layer(p, fill=None, stroke=(1.0, 0.0, 0.0, 1.0), width=4.0)


def square(side=100.0):
    p = QPainterPath()
    p.addRect(QRectF(0, 0, side, side))
    return vector.Layer(p, fill=(0.0, 1.0, 0.0, 1.0))


def xs(layer):
    b = layer.path.boundingRect()
    return round(b.left(), 1), round(b.right(), 1)


class GeometryTests(unittest.TestCase):
    def test_a_stretch_of_a_line(self):
        out = vector.trimmed([line(0, 200)], 25, 75)
        self.assertEqual(len(out), 1)
        self.assertEqual(xs(out[0]), (50.0, 150.0))
        self.assertEqual((out[0].width, out[0].stroke, out[0].fill), (4.0, (1.0, 0.0, 0.0, 1.0), None))       # (its own line)

    def test_the_whole_and_none(self):
        self.assertEqual(xs(vector.trimmed([line(0, 200)], 0, 100)[0]), (0.0, 200.0))
        self.assertEqual(vector.trimmed([line(0, 200)], 40, 40), [])
        self.assertEqual(vector.trimmed([line(0, 200)], 80, 20), [])

    def test_offset_moves_the_stretch_along_an_open_line_and_stops_at_its_ends(self):
        self.assertEqual(xs(vector.trimmed([line(0, 200)], 0, 50, offset=25)[0]), (50.0, 150.0))
        self.assertEqual(xs(vector.trimmed([line(0, 200)], 0, 50, offset=75)[0]), (150.0, 200.0))       # (cut at the end: no wrapping)

    def test_a_filled_shape_becomes_a_line_of_its_colour(self):
        out = vector.trimmed([square()], 0, 50)
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0].fill)
        self.assertEqual((out[0].stroke, out[0].width), ((0.0, 1.0, 0.0, 1.0), 8.0))
        b = out[0].path.boundingRect()
        self.assertAlmostEqual(b.width() + b.height(), 200.0, delta=1.0)          # (half the outline's 400 px: two sides)
        self.assertEqual(vector.trimmed([square()], 0, 50, width=20)[0].width, 20.0)

    def test_a_closed_outline_goes_round(self):
        q = vector.trimmed([square()], 0, 25, offset=87.5)[0].path           # (a quarter, from the middle of the left side round the corner)
        self.assertEqual((q.elementAt(0).x, q.elementAt(0).y), (0.0, 50.0))
        b = q.boundingRect()
        self.assertEqual((round(b.top()), round(b.bottom())), (0, 50))
        full = vector.trimmed([square()], 0, 100)[0].path
        self.assertTrue(full.elementCount() >= 5)

    def test_points_spaced_along_a_line(self):
        out = vector.dotted([line(0, 100)], 5, 0, 100, 10)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0].fill, out[0].stroke), ((1.0, 0.0, 0.0, 1.0), None))
        b = out[0].path.boundingRect()
        self.assertEqual((round(b.left()), round(b.right())), (-5, 105))          # (a dot at each end: 0 and 100, 10 px across)
        for x in (0, 25, 50, 75, 100):
            self.assertTrue(out[0].path.contains(QPointF(x, 0)), x)
        self.assertFalse(out[0].path.contains(QPointF(12.5, 0)))

    def test_points_round_a_closed_outline_have_no_double_at_the_start(self):
        path = vector.dotted([square()], 4, 0, 100, 6)[0].path
        for pt in ((0, 0), (100, 0), (100, 100), (0, 100)):
            self.assertTrue(path.contains(QPointF(*pt)), pt)
        self.assertEqual(path.elementCount(), 4 * 13)                          # (four circles of Qt's 13 elements)

    def test_one_point_sits_in_the_middle_of_its_stretch(self):
        path = vector.dotted([line(0, 100)], 1, 20, 60, 4)[0].path
        self.assertTrue(path.contains(QPointF(40, 0)))


class MoreGeometryTests(unittest.TestCase):
    def test_appearance_changes_only_what_is_asked(self):
        out = vector.appearance([square()], fill=(1.0, 0.0, 0.0, 1.0))
        self.assertEqual((out[0].fill, out[0].stroke), ((1.0, 0.0, 0.0, 1.0), None))
        out = vector.appearance([square()], fill=False, stroke=(0.0, 0.0, 1.0, 1.0))
        self.assertEqual((out[0].fill, out[0].stroke, out[0].width), (None, (0.0, 0.0, 1.0, 1.0), 4.0))

    def test_offset_grows_and_shrinks(self):
        b = vector.offset_path([square(100)], 10)[0].path.boundingRect()
        self.assertEqual((round(b.left()), round(b.right())), (-10, 110))
        b = vector.offset_path([square(100)], -10)[0].path.boundingRect()
        self.assertEqual((round(b.left()), round(b.right())), (10, 90))

    def test_outline_makes_a_ring_of_the_stroke(self):
        lay = vector.Layer(square(100).path, None, (1.0, 0.0, 0.0, 1.0), 10.0)
        out = vector.outlined([lay], 0)[0]
        self.assertEqual((out.fill, out.stroke), ((1.0, 0.0, 0.0, 1.0), None))
        self.assertFalse(out.path.contains(QPointF(50, 50)))
        self.assertTrue(out.path.contains(QPointF(1, 50)))

    def test_rounded_corners_leave_the_corner_empty(self):
        out = vector.rounded([square(100)], 20)[0]
        self.assertFalse(out.path.contains(QPointF(1, 1)))
        self.assertTrue(out.path.contains(QPointF(50, 50)))
        self.assertEqual(out.path.boundingRect().width(), 100.0)

    def test_reverse_swaps_the_ends(self):
        out = vector.reversed_path([line(0, 200)])[0]
        self.assertEqual((out.path.elementAt(0).x, out.path.elementAt(1).x), (200.0, 0.0))

    def test_mirror_adds_the_flipped_one(self):
        out = vector.mirrored([vector.Layer(line(10, 50).path, None, (1, 0, 0, 1), 2.0)], "x", True, True)
        self.assertEqual(len(out), 2)
        self.assertEqual(xs(out[1]), (-50.0, -10.0))
        self.assertEqual(len(vector.mirrored([square()], "xy", False, True)), 4)
        self.assertEqual(len(vector.mirrored([square()], "xy", False, False)), 1)

    def test_array_steps(self):
        out = vector.arrayed([square(10)], 4, 30, 0)
        self.assertEqual(len(out), 4)
        self.assertEqual(xs(out[3]), (90.0, 100.0))
        self.assertEqual(len(vector.arrayed([], 4, 30, 0)), 0)

    def test_wave_moves_the_line_sideways_by_at_most_the_height(self):
        out = vector.waved([line(0, 240)], 10, 60)[0]
        b = out.path.boundingRect()
        self.assertAlmostEqual(b.top(), -10.0, delta=0.6)
        self.assertAlmostEqual(b.bottom(), 10.0, delta=0.6)
        self.assertEqual(len(vector.waved([line(0, 240)], 0, 60)), 1)

    def test_noise_is_repeatable_and_bounded(self):
        a = vector.noised([line(0, 240)], 8, 50, seed=3)[0].path.boundingRect()
        b = vector.noised([line(0, 240)], 8, 50, seed=3)[0].path.boundingRect()
        c = vector.noised([line(0, 240)], 8, 50, seed=4)[0].path.boundingRect()
        self.assertEqual((a.top(), a.bottom()), (b.top(), b.bottom()))
        self.assertNotEqual((a.top(), a.bottom()), (c.top(), c.bottom()))
        self.assertLessEqual(max(abs(a.top()), abs(a.bottom())), 8.0 + 1e-6)

    def test_vertices_are_the_corners(self):
        out = vector.vertices([square(100)], 6)
        self.assertEqual(len(out), 1)
        self.assertEqual(sorted((round(x), round(y)) for x, y, *_ in out[0].points), [(0, 0), (0, 100), (100, 0), (100, 100)])
        c = QPainterPath()
        c.moveTo(0, 0)
        c.cubicTo(10, 50, 60, 50, 100, 0)
        self.assertEqual(len(vector.vertices([vector.Layer(c)], 6)[0].points), 2)       # (the handles are not points)
        self.assertEqual(len(vector.connected(vector.vertices([square(100)], 6), True, 2.0)), 1)

    def test_selector_limits_the_wave_to_a_stretch(self):
        out = vector.waved([line(0, 240)], 10, 60, sel=(0.0, 50.0, 0.0))[0]
        ys = [out.path.elementAt(i).y for i in range(out.path.elementCount()) if out.path.elementAt(i).x > 125]
        self.assertTrue(all(abs(y) < 1e-6 for y in ys))
        soft = vector.waved([line(0, 240)], 10, 60, sel=(0.0, 50.0, 40.0))[0].path.boundingRect()
        self.assertLessEqual(soft.height(), 20.5)

    def test_selector_limits_the_rounding(self):
        out = vector.rounded([square(100)], 20, (0.0, 30.0, 0.0))[0].path
        self.assertFalse(out.contains(QPointF(1, 1)))
        self.assertTrue(out.contains(QPointF(99, 99)))

    def test_move_points_keeps_curves_and_moves_what_is_asked(self):
        out = vector.moved_points([square(100)], 10, 0)[0].path.boundingRect()
        self.assertEqual((round(out.left()), round(out.right())), (10, 110))
        c = QPainterPath()
        c.moveTo(0, 0)
        c.cubicTo(10, 50, 60, 50, 100, 0)
        m = vector.moved_points([vector.Layer(c)], 0, 20)[0].path
        self.assertEqual([m.elementAt(i).y for i in range(4)], [20, 70, 70, 20])
        half = vector.moved_points([vector.Layer(c)], 0, 20, sel=(0.0, 0.0))[0].path
        self.assertEqual([half.elementAt(i).y for i in range(4)], [20, 70, 50, 0])
        n1 = vector.moved_points([square(100)], 0, 0, 10, 40, 1)[0].path.boundingRect()
        self.assertNotEqual((n1.left(), n1.top()), (0.0, 0.0))

    def test_connect_can_smooth_and_fill(self):
        pts = vector.dotted([square(100)], 4, 0, 100, 6)
        out = vector.connected(pts, True, 3.0, 100.0, True)[0]
        self.assertIsNotNone(out.fill)
        self.assertGreater(out.path.elementCount(), 5)

    def test_simplify_drops_points_on_a_line(self):
        p = QPainterPath()
        p.moveTo(0, 0)
        for x in range(10, 101, 10):
            p.lineTo(x, 0.5 if x == 50 else 0)
        out = vector.simplified([vector.Layer(p, fill=None, stroke=(1, 0, 0, 1), width=2)], 2.0)[0].path
        self.assertEqual(out.elementCount(), 2)
        self.assertGreater(vector.simplified([vector.Layer(p)], 0.1)[0].path.elementCount(), 3)

    def test_taper_profile_curve_decides_where_it_is_thick(self):
        bulge = [0.0] * 64 + [1.0] * 64                       # (thin first half, thick second half)
        out = vector.tapered([line(0, 200)], 0, 20, bulge)[0]
        r = out.path.boundingRect()
        self.assertAlmostEqual(r.height(), 20, delta=1)
        self.assertLess(vector.tapered([line(0, 200)], 0, 20, bulge)[0].path.boundingRect().width(), 201)

    def test_taper_is_wide_at_the_start_and_thin_at_the_end(self):
        out = vector.tapered([line(0, 200)], 20, 0)[0]
        self.assertTrue(out.path.contains(QPointF(5, 8)))
        self.assertFalse(out.path.contains(QPointF(190, 5)))
        self.assertIsNone(out.stroke)

    def test_gradient_line_changes_colour(self):
        out = vector.gradient_line([line(0, 200)], (1, 0, 0, 1), (0, 0, 1, 1), 6, 10)
        self.assertEqual(len(out), 10)
        self.assertGreater(out[0].stroke[0], out[-1].stroke[0])
        self.assertLess(out[0].stroke[2], out[-1].stroke[2])

    def test_bend_puts_a_bar_along_a_path(self):
        bar = vector.Layer(QPainterPath())
        bar.path.addRect(QRectF(0, -5, 100, 10))
        down = QPainterPath()
        down.moveTo(0, 0)
        down.lineTo(0, 300)
        out = vector.bent([bar], [vector.Layer(down, None, (1, 1, 1, 1), 2)], True)[0].path.boundingRect()
        self.assertAlmostEqual(out.height(), 300.0, delta=1.0)
        self.assertAlmostEqual(out.width(), 10.0, delta=1.0)
        self.assertEqual(vector.bent([bar], []), [])

    def test_scatter_stays_inside_and_repeats(self):
        a = vector.scattered([square(100)], 25, seed=1, size=4)[0]
        b = vector.scattered([square(100)], 25, seed=1, size=4)[0]
        self.assertEqual(len(a.points), 25)
        self.assertEqual(a.points, b.points)
        self.assertTrue(all(0 <= x <= 100 and 0 <= y <= 100 for x, y, *_ in a.points))
        self.assertNotEqual(a.points, vector.scattered([square(100)], 25, seed=2)[0].points)
        far = vector.scattered([square(100)], 50, seed=1, gap=40)[0].points
        self.assertLess(len(far), 50)
        self.assertTrue(all(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** .5 >= 40 - 1e-6 for i, p in enumerate(far) for q in far[:i]))
        import time
        t0 = time.monotonic()                                                   # (no room for most of them: every try used to look at every point)
        many = vector.scattered([square(1000)], 5000, seed=3, gap=12)[0].points
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertTrue(all(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** .5 >= 12 - 1e-6 for i, p in enumerate(many[:300]) for q in many[:i]))

    def test_grid_points(self):
        g = vector.gridded([square(100)], 50, 50, inside=False)[0]
        self.assertEqual(len(g.points), 9)
        self.assertLess(len(vector.gridded([square(100)], 50, 50, degrees=45, inside=True)[0].points), 20)
        self.assertLessEqual(len(vector.gridded([square(100000)], 1, 1)[0].points), 25000)

    def test_ripples_step_outwards_and_inwards(self):
        out = vector.ripples([square(100)], 3, 10, 2)
        self.assertEqual(len(out), 3)
        self.assertAlmostEqual(out[2].path.boundingRect().left(), -20.0, delta=0.5)
        inward = vector.ripples([square(100)], 3, -10, 2)
        self.assertAlmostEqual(inward[2].path.boundingRect().left(), 20.0, delta=0.5)

    def test_points_by_spacing(self):
        out = vector.dotted([line(0, 200)], 0, 0, 100, 4, spacing=50)[0].points
        self.assertEqual([round(p[0]) for p in out], [0, 50, 100, 150, 200])
        ring = vector.dotted([square(100)], 0, 0, 100, 4, spacing=100)[0].points
        self.assertEqual(len(ring), 4)

    def test_measure_numbers(self):
        sq = [square(100)]
        self.assertAlmostEqual(vector.measure(sq, "length"), 400.0, delta=0.5)
        self.assertAlmostEqual(vector.measure(sq, "面積"), 10000.0, delta=1.0)
        self.assertEqual((vector.measure(sq, "寬"), vector.measure(sq, "height"), vector.measure(sq, "cx")), (100.0, 100.0, 50.0))
        self.assertEqual((vector.measure(sq, "點數"), vector.measure(sq, "輪廓數")), (4.0, 1.0))
        ring = QPainterPath()
        ring.addRect(QRectF(0, 0, 100, 100))
        ring.addRect(QRectF(25, 25, 50, 50))
        self.assertAlmostEqual(vector.measure([vector.Layer(ring)], "area"), 7500.0, delta=1.0)
        self.assertEqual(vector.measure([], "length"), 0.0)

    def test_iterate_copies_the_copies(self):
        tri = QPainterPath()
        tri.moveTo(50, 0)
        tri.lineTo(100, 100)
        tri.lineTo(0, 100)
        tri.closeSubpath()
        maps = [(50, 0, -25, 25), (50, 0, 25, 25), (50, 0, 0, -25)]
        self.assertEqual(len(vector.iterated([vector.Layer(tri)], maps, 3)), 27)
        self.assertEqual(len(vector.iterated([vector.Layer(tri)], maps, 3, keep=True)), 1 + 3 + 9 + 27)
        self.assertEqual(len(vector.iterated([vector.Layer(tri)], maps, 0)), 1)
        b = vector.region(vector.iterated([vector.Layer(tri)], maps, 4)).boundingRect()          # (the same triangle, made of little ones)
        self.assertAlmostEqual(b.width(), 100.0, delta=2.0)
        self.assertLessEqual(len(vector.iterated([square()], maps * 1, 30)), vector.MAX_COPIES)
        spiral = vector.iterated([square(10)], [(90, 20, 0, 0)], 5, keep=True)
        self.assertEqual(len(spiral), 6)

    def test_connect_joins_the_points(self):
        pts = vector.dotted([square(100)], 4, 0, 100, 6)
        out = vector.connected(pts, True, 3.0)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0].fill, out[0].width), (None, 3.0))
        self.assertEqual(vector.connected([square()], False, 3.0), [])


class InstanceTests(unittest.TestCase):
    def test_points_know_where_they_are_and_which_way_the_outline_goes(self):
        pts = vector.dotted([line(0, 100)], 3, 0, 100, 4)[0].points
        self.assertEqual([(round(x), round(y), round(d)) for x, y, d, _f in pts], [(0, 0, 0), (50, 0, 0), (100, 0, 0)])
        self.assertEqual([round(f, 2) for *_a, f in pts], [0.0, 0.5, 1.0])
        down = QPainterPath()
        down.moveTo(0, 0)
        down.lineTo(0, 100)
        pts = vector.dotted([vector.Layer(down, None, (1.0, 1.0, 1.0, 1.0), 2.0)], 2, 0, 100, 4)[0].points
        self.assertEqual(round(pts[0][2]), 90)                                  # (down the canvas)

    def test_points_follow_a_move_and_a_turn(self):
        lay = vector.dotted([line(0, 100)], 2, 0, 100, 4)
        moved = vector.moved(lay, 10, 20)[0].points
        self.assertEqual([(round(x), round(y)) for x, y, *_ in moved], [(10, 20), (110, 20)])
        turned = vector.rotated(lay, 90, about_frame=True)[0].points
        self.assertEqual([(round(x), round(y), round(d)) for x, y, d, _f in turned], [(0, 0, 90), (0, 100, 90)])

    def test_a_copy_of_the_shape_on_every_point(self):
        pts = vector.dotted([line(0, 100)], 3, 0, 100, 4)
        sq = square(10)
        out = vector.instanced(pts, [sq], follow=False)
        self.assertEqual(len(out), 3)
        centres = sorted(round(o.path.boundingRect().center().x()) for o in out)
        self.assertEqual(centres, [0, 50, 100])                               # (the shape's own centre on each point)
        self.assertEqual(vector.instanced([square()], [sq]), [])              # (outlines that are not points: nothing)

    def test_the_copies_turn_to_the_way_the_line_goes_and_take_scale_and_turn(self):
        down = QPainterPath()
        down.moveTo(0, 0)
        down.lineTo(0, 100)
        pts = vector.dotted([vector.Layer(down, None, (1.0, 1.0, 1.0, 1.0), 2.0)], 2, 0, 100, 4)
        bar = QPainterPath()
        bar.addRect(QRectF(-20, -2, 40, 4))                                    # (a bar pointing right)
        follow = vector.instanced(pts, [vector.Layer(bar)], follow=True)
        box = follow[0].path.boundingRect()
        self.assertAlmostEqual(box.width(), 4.0, delta=0.1)                    # (now pointing down: tall)
        self.assertAlmostEqual(box.height(), 40.0, delta=0.1)
        still = vector.instanced(pts, [vector.Layer(bar)], follow=False)[0].path.boundingRect()
        self.assertAlmostEqual(still.width(), 40.0, delta=0.1)
        big = vector.instanced(pts, [vector.Layer(bar)], follow=False, scale=200)[0].path.boundingRect()
        self.assertAlmostEqual(big.width(), 80.0, delta=0.1)
        extra = vector.instanced(pts, [vector.Layer(bar)], follow=False, rotate=90)[0].path.boundingRect()
        self.assertAlmostEqual(extra.height(), 40.0, delta=0.1)


class NodeTests(unittest.TestCase):
    def graph(self, op, **params):
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        node = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": op})
        shape = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "shape", "asset": {"key": "shape.rect", "colors": ("#ffffff", "#000000")}})
        edit.connect_graph(p, "c1", eff["id"], shape, node, "v1")
        for k, v in params.items():
            eff["params"][ng.param_key(node, k)] = v
        return eff, node

    def layers(self, eff, node):
        return render.Renderer().vector_layers(eff, eff["graph"], node, 0, (1920, 1080), 30)

    def test_the_nodes_are_in_the_path_menu_and_take_one_input(self):
        for op in ("trim", "points"):
            self.assertIn(op, ng.SINGLE_OPS)
            self.assertEqual(ng.vecop_def({"op": op, "kind": "vector", "type": "source"}).category, "路徑")
        eff, node = self.graph("trim")
        with self.assertRaises(edit.EditError):
            edit.node_item(proj(), "c1", eff["id"], node, "add")

    def test_trim_node_takes_its_numbers(self):
        eff, node = self.graph("trim", start=0.0, end=50.0, width=12.0)
        out = self.layers(eff, node)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0].width, out[0].fill), (12.0, None))
        whole = self.layers(*self.graph("trim"))
        self.assertGreater(whole[0].path.length(), out[0].path.length() * 1.8)

    def test_instance_node_puts_the_shape_on_the_points(self):
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        add = lambda node: edit.add_graph_node(p, "c1", eff["id"], node)
        points = add({"type": "source", "kind": "vector", "op": "points"})
        inst = add({"type": "source", "kind": "vector", "op": "instance"})
        ring = add({"type": "source", "kind": "shape", "asset": {"key": "shape.circle", "colors": ("#ffffff", "#000000")}})
        star = add({"type": "source", "kind": "shape", "asset": {"key": "shape.star", "colors": ("#ffffff", "#000000")}})
        eff["sources"][star].update(w=0.05, h=0.05)
        edit.connect_graph(p, "c1", eff["id"], ring, points, "v1")
        edit.connect_graph(p, "c1", eff["id"], points, inst, "v1")
        edit.connect_graph(p, "c1", eff["id"], star, inst, "v2")
        eff["params"][ng.param_key(points, "count")] = 8
        eff["params"][ng.param_key(inst, "follow")] = False
        out = self.layers(eff, inst)
        self.assertEqual(len(out), 8)
        self.assertEqual([s for s, _ in ng.sockets(eff["graph"]["nodes"][inst]) if s.startswith("v")], ["v1", "v2"])
        with self.assertRaises(edit.EditError):
            edit.node_item(p, "c1", eff["id"], inst, "add")
        self.assertEqual(self.layers(eff, points)[0].path.elementCount(), 8 * 13)     # (the points node alone still gives its dots)

    def test_points_node_takes_its_numbers(self):
        eff, node = self.graph("points", count=6, size=10.0)
        out = self.layers(eff, node)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].path.elementCount(), 6 * 13)


class WarpTests(unittest.TestCase):
    def test_twist_bends_straight_edges_and_keeps_the_far_corners(self):
        out = vector.twisted([square(100)], 180.0)
        box = out[0].path.boundingRect()
        self.assertGreater(out[0].path.elementCount(), 8)                  # (more points: the edges are curved now)
        self.assertAlmostEqual(box.center().x(), 50.0, delta=6.0)
        self.assertEqual(vector.twisted([square(100)], 0.0)[0].path.elementCount(), square(100).path.elementCount())

    def test_bloat_puffs_the_edges_out_and_pucker_caves_them_in(self):
        base = square(100).path.boundingRect()
        bloat = vector.bulged([square(100)], 50.0)[0].path
        pucker = vector.bulged([square(100)], -50.0)[0].path
        self.assertGreater(bloat.pointAtPercent(0.125).x() if False else bloat.boundingRect().width(), 0)
        mid = lambda p: min(abs(p.pointAtPercent(f).x() - 50.0) for f in (0.0, 0.25, 0.5, 0.75))
        # the middle of an edge: further out than the edge for bloat, further in for pucker
        edges = lambda p: [p.pointAtPercent(f) for f in (0.125, 0.375, 0.625, 0.875)]
        self.assertTrue(any(abs(q.x() - 50) > 55 or abs(q.y() - 50) > 55 for q in edges(bloat)))
        self.assertTrue(all(max(abs(q.x() - 50), abs(q.y() - 50)) < 45 for q in edges(pucker)))
        self.assertEqual(vector.bulged([], 50.0), [])
        self.assertEqual(len(vector.bulged([square(100)], 0.0)), 1)


class MeasurePieceTests(unittest.TestCase):
    def two(self):
        p = QPainterPath()
        p.addRect(QRectF(0, 0, 20, 20))
        p.addRect(QRectF(100, 0, 40, 20))
        return [vector.Layer(p)]

    def test_one_piece_of_many(self):
        L, S = self.two(), vector.SPLITS[1]
        self.assertEqual(vector.measure(L, "寬"), 140.0)
        self.assertEqual(vector.measure(L, "寬", S, 1), 20.0)
        self.assertEqual(vector.measure(L, "寬", S, 2), 40.0)
        self.assertEqual(vector.measure(L, "寬", S, 3), 20.0)                   # (past the last it goes round)
        self.assertEqual(vector.measure(L, "輪廓數", S, 0), 2.0)
        self.assertEqual(vector.measure(L, "中心 X", S, 2), 120.0)

    def test_start_and_end(self):
        line = QPainterPath()
        line.moveTo(10, 20)
        line.lineTo(90, 60)
        L = [vector.Layer(line, fill=None, stroke=(1, 1, 1, 1), width=2.0)]
        self.assertEqual((vector.measure(L, "起點 X"), vector.measure(L, "起點 Y"), vector.measure(L, "終點 X"), vector.measure(L, "終點 Y")),
                         (10.0, 20.0, 90.0, 60.0))


class RandomTests(unittest.TestCase):
    def pieces(self):
        p = QPainterPath()
        for x in (0, 40, 80, 120):
            p.addRect(QRectF(x, 0, 20, 20))
        return vector.Layer(p, fill=(1.0, 0.0, 0.0, 1.0))

    def test_every_piece_gets_its_own_number_and_the_same_every_time(self):
        a = vector.randomized([self.pieces()], vector.SPLITS[1], 1, (30.0, 30.0), 0, 0, 100, 0, 0)
        b = vector.randomized([self.pieces()], vector.SPLITS[1], 1, (30.0, 30.0), 0, 0, 100, 0, 0)
        c = vector.randomized([self.pieces()], vector.SPLITS[1], 2, (30.0, 30.0), 0, 0, 100, 0, 0)
        tops = lambda out: [round(l.path.boundingRect().top(), 2) for l in out]
        self.assertEqual(len(a), 4)
        self.assertEqual(tops(a), tops(b))
        self.assertNotEqual(tops(a), tops(c))
        self.assertGreater(len(set(tops(a))), 1)

    def test_colour_and_opacity_change_by_piece(self):
        out = vector.randomized([self.pieces()], vector.SPLITS[1], 3, (0.0, 0.0), 0, 0, 20, 90, 0)
        self.assertGreater(len({tuple(round(x, 2) for x in l.fill) for l in out}), 1)
        self.assertTrue(all(0.19 <= l.fill[3] <= 1.0 for l in out))
        self.assertEqual(vector.randomized([], vector.SPLITS[1], 0, (1, 1), 1, 1, 50, 1, 1), [])


class InkedTests(unittest.TestCase):
    def line(self):
        p = QPainterPath()
        p.moveTo(0, 0)
        p.lineTo(200, 0)
        return vector.Layer(p, fill=None, stroke=(1.0, 1.0, 1.0, 1.0), width=2.0)

    def test_width_and_colour_change_along_the_line(self):
        out = vector.inked([self.line()], 0.0, 20.0, 0.0, 50.0, (1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1), steps=10, shift=0.0, ease=False)
        self.assertEqual(len(out), 10)
        heights = [l.path.boundingRect().height() for l in out]
        self.assertGreater(heights[4], heights[0])
        self.assertGreater(heights[4], heights[9])
        self.assertGreater(out[0].fill[0], 0.5)                     # (red at the start)
        self.assertGreater(out[-1].fill[2], 0.5)                    # (blue at the end)

    def test_shift_slides_the_pattern(self):
        a = vector.inked([self.line()], 0.0, 20.0, 0.0, 50.0, (1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1), steps=10, shift=0.0)
        b = vector.inked([self.line()], 0.0, 20.0, 0.0, 50.0, (1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1), steps=10, shift=30.0)
        self.assertNotEqual([l.path.boundingRect().height() for l in a], [l.path.boundingRect().height() for l in b])


class StaggerTests(unittest.TestCase):
    def text(self):
        p = QPainterPath()
        for x in (0, 22, 44, 100, 122):
            p.addRect(QRectF(x, 0, 20, 30))
        p.addRect(QRectF(5, 5, 5, 5))                       # (the hole of a letter)
        p.addRect(QRectF(0, 60, 20, 30))
        return vector.Layer(p)

    def test_pieces_are_letters_words_lines(self):
        self.assertEqual(vector.SPLITS, ng.SPLITS)
        got = [len(vector.pieces([self.text()], m)) for m in vector.SPLITS]
        self.assertEqual(got, [1, 6, 3, 2])

    def test_progress_brings_the_pieces_in_one_after_the_other(self):
        lay = self.text()
        at = lambda p: [round(x.path.boundingRect().top(), 1) for x in vector.staggered([lay], vector.SPLITS[1], p, 100.0, (0.0, -50.0), 0, 100, 100)]
        self.assertEqual(at(100.0), at(100.0))
        start, mid, end = at(0.0), at(50.0), at(100.0)
        self.assertTrue(all(a == -50.0 or a == 10.0 for a in start[:5]) or start[0] < 0)
        self.assertEqual(sorted(end), [0.0, 0.0, 0.0, 0.0, 0.0, 60.0])
        self.assertLess(mid[0], 1.0)                         # (the first is nearly there, the last still on its way)
        self.assertLess(mid[-2], mid[-1] + 100)
        self.assertTrue(mid[-1] < 60.0 - 1.0)

    def test_opacity_and_nothing(self):
        lay = self.text()
        out = vector.staggered([lay], vector.SPLITS[2], 0.0, 0.0, (0.0, 0.0), 0, 100, 0)
        self.assertTrue(all(o.fill[3] == 0.0 for o in out))
        self.assertEqual(vector.staggered([], vector.SPLITS[1], 10.0, 0, (0, 0), 0, 100, 100), [])


class MoreNodeTests(unittest.TestCase):
    graph = NodeTests.graph
    layers = NodeTests.layers

    def test_every_new_node_gives_layers(self):
        for op in ("appearance", "offset", "outline", "round", "reverse", "mirror", "array", "wave", "noise", "vertices", "movepoints", "simplify", "taper", "gradline", "scatter", "grid", "ripple", "twist", "bulge", "stagger", "inked", "random",
                   "subdivide", "smooth", "zigzag", "warp", "freedistort", "scribble", "dash", "arrow", "pathfinder", "tile"):
            eff, node = self.graph(op)
            self.assertTrue(self.layers(eff, node), op)

    def test_bend_node_has_two_inputs(self):
        eff, node = self.graph("bend")
        self.assertIn("bend", ng.DUAL_OPS)
        self.assertEqual([lab for sock, lab in ng.sockets(eff["graph"]["nodes"][node]) if not sock.startswith(ng.PARAM)], ["形狀", "路徑"])
        self.assertEqual(self.layers(eff, node), [])                           # (no path yet)

    def test_measure_node_gives_a_number_that_drives_a_path_node(self):
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        g = eff["graph"]
        shape = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "shape", "asset": {"key": "shape.rect", "colors": ("#ffffff", "#000000")}})
        eff["sources"][shape].update(cx=0.0, w=0.1, h=0.1)
        meas = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "measure"})
        mul = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/math"})
        move = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "array"})
        edit.connect_graph(p, "c1", eff["id"], shape, meas, "v1")
        edit.connect_graph(p, "c1", eff["id"], shape, move, "v1")
        edit.connect_graph(p, "c1", eff["id"], meas, mul, "src")
        eff["params"][ng.param_key(mul, "op")] = "相乘"
        eff["params"][ng.param_key(mul, "value")] = 0.01
        edit.connect_graph(p, "c1", eff["id"], mul, move, ng.PARAM + "count")
        r = render.Renderer()
        d = (1920, 1080)
        expect = vector.measure(r.vector_layers(eff, g, shape, 0, d, 30), "length") * 0.01
        self.assertGreater(expect, 1.0)
        self.assertAlmostEqual(r.number_of(eff, g, meas, 0, d, 30), expect / 0.01, places=3)
        self.assertAlmostEqual(r.number_of(eff, g, mul, 0, d, 30), expect, places=3)
        self.assertEqual(len(r.vector_layers(eff, g, move, 0, d, 30)), round(expect))      # (the number is the number of copies)
        was = [dict(l) for l in g["links"]]
        edit.connect_graph(p, "c1", eff["id"], meas, move, "v1")                           # (a number is no outline: linked, and wrong)
        self.assertIsNotNone(ng.validate.why(g, meas, move, "v1"))
        g["links"][:] = was
        self.assertEqual(ng.validate.errors(g), [])
        eff["params"][ng.param_key(mul, "value")] = 1000.0                             # (far more than 陣列's 1000 copies: kept to its range)
        self.assertEqual(r.pvalue(eff, g, move, 0, d, 30, "count", 5), 1000.0)

    def test_measure_node_becomes_a_value_for_the_picture_graph(self):
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        meas = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "measure"})
        node = ng.add_node(eff["graph"], {"type": ng.SOURCE, "kind": "vector", "op": "measure"})
        self.assertEqual(ng.outputs(eff["graph"]["nodes"][meas]), [("", "數值")])
        self.assertEqual(ng.output_shape(eff["graph"], meas), "single")
        flat = ng._measured(eff["graph"], eff["params"], lambda nid: 42.0, {})
        self.assertEqual(flat["nodes"][meas]["ref"], ng.CONSTANTS["float"])
        self.assertEqual(eff["params"][ng.param_key(meas, "value")], 42.0)

    def loop(self, count=3, keep=False, mid=("rotate",)):
        """shape -> 迴圈起點 -> mid nodes -> 迴圈終點: (effect, params owner, the end, the nodes between)."""
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        shape = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "shape", "asset": {"key": "shape.rect", "colors": ("#ffffff", "#000000")}})
        eff["sources"][shape].update(cx=0.0, cy=0.0, w=0.1, h=0.1)
        add = lambda op: edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": op})
        start = add("loop_in")                                         # (its 重複輸出 comes with it, linked)
        end = eff["graph"]["nodes"][start]["pair"]
        nodes = [add(op) for op in mid]
        chain = [shape, start] + nodes + [end]
        for a, b in zip(chain, chain[1:]):
            edit.connect_graph(p, "c1", eff["id"], a, b, "v1")
        eff["params"][ng.param_key(start, "count")] = count
        eff["params"][ng.param_key(end, "keep")] = keep
        return eff, end, nodes, start, p

    def angle_of(self, layer):
        path = layer.path
        a, b = path.elementAt(0), path.elementAt(1)
        import math
        return round(math.degrees(math.atan2(b.y - a.y, b.x - a.x)) % 360)

    def test_loop_repeats_what_is_between_start_and_end(self):
        eff, end, (rot,), start, p = self.loop(count=3)
        eff["params"][ng.param_key(rot, "angle")] = 10.0
        out = render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        self.assertEqual(len(out), 1)
        self.assertEqual(self.angle_of(out[0]), 30)                 # (3 rounds of 10 degrees)
        eff["params"][ng.param_key(end, "keep")] = True
        out = render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        self.assertEqual([self.angle_of(l) for l in out], [0, 10, 20, 30])
        eff["params"][ng.param_key(start, "count")] = 0
        self.assertEqual(len(render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)), 1)

    def test_loop_round_number_changes_every_round(self):
        eff, end, (rot,), start, p = self.loop(count=4)
        it = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "iteration"})
        edit.connect_graph(p, "c1", eff["id"], it, rot, ng.PARAM + "angle")
        r = render.Renderer()
        out = r.vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        self.assertEqual(self.angle_of(out[0]), 0 + 1 + 2 + 3)       # (the round numbers 0, 1, 2, 3 added up)
        self.assertEqual(r.number_of(eff, eff["graph"], it, 0, (1920, 1080), 30), 0.0)       # (outside a loop: 0)
        self.assertEqual(ng.outputs(eff["graph"]["nodes"][it]), [("", "數值")])
        self.assertEqual(ng.sockets(eff["graph"]["nodes"][it]), [])

    def test_loops_inside_loops_pair_up_like_brackets(self):
        eff, outer_end, (rot,), outer_start, p = self.loop(count=2)
        eff["params"][ng.param_key(rot, "angle")] = 5.0
        # between the rotate and the outer end: a loop of its own that doubles the copies with 相加 of itself is overkill; use move twice
        inner_in = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "loop_in"})
        inner_out = eff["graph"]["nodes"][inner_in]["pair"]
        mv = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "move"})
        eff["params"][ng.param_key(mv, "offset")] = [10.0, 0.0]
        eff["params"][ng.param_key(inner_in, "count")] = 3
        edit.connect_graph(p, "c1", eff["id"], rot, inner_in, "v1")
        edit.connect_graph(p, "c1", eff["id"], inner_in, mv, "v1")
        edit.connect_graph(p, "c1", eff["id"], mv, inner_out, "v1")
        edit.connect_graph(p, "c1", eff["id"], inner_out, outer_end, "v1")
        g = eff["graph"]
        self.assertEqual(render.Renderer.loop_start(g, inner_out), inner_in)
        self.assertEqual(render.Renderer.loop_start(g, outer_end), outer_start)
        out = render.Renderer().vector_layers(eff, g, outer_end, 0, (1920, 1080), 30)
        self.assertEqual(self.angle_of(out[0]), 10)                  # (two outer rounds of 5 degrees)
        self.assertAlmostEqual(out[0].path.boundingRect().center().x(), 2 * 3 * 10.0, delta=2.0)      # (and 2 x 3 moves of 10)

    def test_the_node_editor_draws_the_loop_nodes(self):
        from kiasecut.ui.node_editor import NodeEditor
        eff, end, (rot,), start, p = self.loop(count=3)
        it = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "iteration"})
        edit.connect_graph(p, "c1", eff["id"], it, rot, ng.PARAM + "angle")
        ed = NodeEditor()
        ed.resize(900, 500)
        ed.show()
        ed.show_clip(edit.find(p, "c1")[1])
        APP.processEvents()
        items = ed.view.items_by_id
        labels = lambda nid: [r.get("shown") for r in items[nid].rows if r["kind"] == "image"]
        self.assertEqual(labels(start), ["起始"])
        self.assertIn("次數", [r["p"].label for r in items[start].rows if r["kind"] == "param"])
        self.assertEqual([r["kind"] for r in items[it].rows if r["kind"] == "out"], ["out"])         # (a number out, no inputs)
        self.assertEqual([r for r in items[it].rows if r["kind"] == "image"], [])
        ed.close()

    def test_loop_nodes_alone_pass_the_input_on(self):
        eff, end, nodes, start, p = self.loop(mid=())
        self.assertEqual(len(render.Renderer().vector_layers(eff, eff["graph"], start, 0, (1920, 1080), 30)), 1)
        eff["params"][ng.param_key(start, "count")] = 200
        self.assertEqual(len(render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)), 1)

    def test_an_old_loop_without_a_pair_still_runs_and_pairs_up_on_load(self):
        eff, end, (rot,), start, p = self.loop(count=3)
        g = eff["graph"]
        for n in (start, end):
            g["nodes"][n].pop("pair")
        eff["params"][ng.param_key(end, "count")] = 2                   # (an old project kept 次數 on the 迴圈終點)
        del eff["params"][ng.param_key(start, "count")]
        eff["params"][ng.param_key(rot, "angle")] = 10.0
        out = render.Renderer().vector_layers(eff, g, end, 0, (1920, 1080), 30)
        self.assertEqual(self.angle_of(out[0]), 20)
        ng.migrate(g)
        self.assertEqual((g["nodes"][start]["pair"], g["nodes"][end]["pair"]), (end, start))

    def test_the_zone_input_gives_its_round_number(self):
        eff, end, (rot,), start, p = self.loop(count=4)
        edit.connect_graph(p, "c1", eff["id"], start, rot, ng.PARAM + "angle", "index")
        out = render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        self.assertEqual(self.angle_of(out[0]), 0 + 1 + 2 + 3)
        self.assertEqual(ng.outputs(eff["graph"]["nodes"][start]), [("", "形狀"), ("index", "第幾次")])

    def test_a_picture_goes_into_instance_on_points(self):
        import tempfile
        from PySide6.QtGui import QColor, QImage
        path = os.path.join(tempfile.mkdtemp(), "red.png")
        im = QImage(40, 20, QImage.Format_ARGB32)
        im.fill(QColor(255, 0, 0))
        im.save(path)
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        add = lambda node: edit.add_graph_node(p, "c1", eff["id"], node)
        pic = add({"type": "source", "kind": "image"})
        eff["sources"][pic].update(kind="image", image=path, img_w=40, img_h=20, cx=0.0, cy=0.0, w=0.05, h=0.05)
        line, pts, inst = (add({"type": "source", "kind": "vector", "op": op}) for op in ("line", "points", "instance"))
        eff["params"][ng.param_key(pts, "count")] = 5
        eff["params"][ng.param_key(inst, "follow")] = False
        edit.connect_graph(p, "c1", eff["id"], line, pts, "v1")
        edit.connect_graph(p, "c1", eff["id"], pts, inst, "v1")
        edit.connect_graph(p, "c1", eff["id"], pic, inst, "v2")              # (a PNG: no outline of its own, a rectangle of its picture)
        r = render.Renderer()
        layers = r.vector_layers(eff, eff["graph"], inst, 0, (1920, 1080), 30)
        self.assertEqual(len(layers), 5)
        drawn, _placed = r.vector_source(eff, inst, eff["sources"].get(inst) or {}, 0, (1920, 1080))
        at = lambda x, y: drawn.pixelColor(round(x * drawn.width() / 1920), round(y * drawn.height() / 1080))
        first = layers[0].path.boundingRect().center()
        self.assertEqual(at(960 + first.x(), 540 + first.y()).red(), 255)     # (the picture is where the first point is)
        self.assertEqual(at(960 + first.x(), 540 + first.y()).green(), 0)
        self.assertEqual(at(960, 540 + 200).alpha(), 0)                       # (nothing off the line)

    def walk(self, turn_from=None, zone="for_in"):
        """line -> 5 points -> 迴圈區域 (次數 = 取點數量): every round 取第幾個點 (第幾次) -> 放實例到點上 (a square, turned by
        turn_from: "zone" the round, "index" a 索引 node, None not at all) and 相加 with 上一次的輸出."""
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        add = lambda node: edit.add_graph_node(p, "c1", eff["id"], node)
        vec = lambda op: add({"type": "source", "kind": "vector", "op": op})
        link = lambda a, b, sk, o=None: edit.connect_graph(p, "c1", eff["id"], a, b, sk, o)
        line, pts, many, pick, inst, both = vec("line"), vec("points"), vec("point_count"), vec("pick_point"), vec("instance"), vec("add")
        sq = add({"type": "source", "kind": "shape", "asset": {"key": "shape.rect", "colors": ("#ffffff", "#000000")}})
        eff["sources"][sq].update(cx=0.0, cy=0.0, w=0.01, h=0.01)
        one = zone != "for_in"                                              # (the 迴圈區域 every kind of node shares, or an older project's path zone)
        start = add({"type": ng.FILTER, "ref": ng.LOOP_IN}) if one else vec("for_in")
        end = eff["graph"]["nodes"][start]["pair"]
        sock, given = ("src", "element") if one else ("v1", None)
        eff["params"][ng.param_key(pts, "count")] = 5
        eff["params"][ng.param_key(inst, "follow")] = False
        link(line, pts, "v1"), link(pts, many, "v1"), link(pts, start, sock), link(many, start, ng.PARAM + "count")
        link(start, pick, "v1", given), link(start, pick, ng.PARAM + "index", "index")
        link(pick, inst, "v1"), link(sq, inst, "v2")
        link(start, both, "v1", "prev"), link(inst, both, "v2"), link(both, end, sock)
        if turn_from == "zone":
            link(start, inst, ng.PARAM + "rotate", "index")
        elif turn_from == "index":
            idx = add({"type": ng.FILTER, "ref": ng.INDEX})
            link(idx, inst, ng.PARAM + "rotate", "index")
        return eff, pts, inst, end, p

    def test_the_zone_of_every_kind_walks_the_points_as_the_path_zone_does(self):
        r = render.Renderer()
        old, new = self.walk("zone"), self.walk("zone", zone="loop")
        boxes = lambda w: [lay.path.boundingRect() for lay in r.vector_layers(w[0], w[0]["graph"], w[3], 0, (1920, 1080), 30)]
        self.assertEqual(len(boxes(new)), 5)
        self.assertEqual(boxes(new), boxes(old))
        self.assertEqual(ng.validate.errors(new[0]["graph"]), [])

    def test_a_loop_walks_every_point_with_pick_point(self):
        eff, pts, inst, end, p = self.walk("zone")
        r = render.Renderer()
        marks = [pt for lay in r.vector_layers(eff, eff["graph"], pts, 0, (1920, 1080), 30) for pt in lay.points]
        out = r.vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        self.assertEqual(len(out), 5)                                   # (5 rounds, 上一次的輸出 + this round's square)
        for lay, (x, y, _d, _f) in zip(out, marks):
            c = lay.path.boundingRect().center()
            self.assertAlmostEqual(c.x(), x, delta=0.5)
            self.assertAlmostEqual(c.y(), y, delta=0.5)
        self.assertEqual([self.angle_of(l) for l in out], [0, 1, 2, 3, 4])

    def test_an_index_node_gives_the_round(self):
        eff, pts, inst, end, p = self.walk("index")
        out = render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        self.assertEqual([self.angle_of(l) for l in out], [0, 1, 2, 3, 4])
        idx = next(n for n, d in eff["graph"]["nodes"].items() if d.get("ref") == ng.INDEX)
        self.assertEqual(render.Renderer().number_of(eff, eff["graph"], idx, 0, (1920, 1080), 30, "index"), 0.0)   # (outside: 0)

    def test_random_value_in_a_loop_differs_per_round(self):
        eff, pts, inst, end, p = self.walk()
        r_ = edit.add_graph_node(p, "c1", eff["id"], {"type": ng.FILTER, "ref": ng.RANDOM})
        eff["params"][ng.param_key(r_, "max_f")] = 90.0
        edit.connect_graph(p, "c1", eff["id"], r_, inst, ng.PARAM + "rotate")
        out = render.Renderer().vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        got = [self.angle_of(l) for l in out]
        self.assertEqual(got, [round(90.0 * ng.random_float(0, k)) % 360 for k in range(5)])

    def test_the_iteration_is_a_whole_number_not_an_outline(self):
        eff, pts, inst, end, p = self.walk()
        g = eff["graph"]
        start = g["nodes"][end]["pair"]
        self.assertEqual(ng.output_shape(g, start, "index"), "single")      # (a circle, as a number)
        self.assertEqual(ng.output_shape(g, start, "prev"), "field")
        self.assertTrue(ng.number_output(g["nodes"][start], "index"))
        edit.connect_graph(p, "c1", eff["id"], start, inst, "v2", "index")  # (no outline comes out of it: linked, and wrong)
        self.assertIsNotNone(ng.validate.why(g, start, inst, "v2", "index"))

    def test_what_is_the_same_every_round_is_worked_out_once(self):
        eff, pts, inst, end, p = self.walk("zone")
        r, calls = render.Renderer(), []
        real = vector.dotted

        def counted(*a, **k):
            calls.append(1)
            return real(*a, **k)
        vector.dotted = counted
        try:
            out = r.vector_layers(eff, eff["graph"], end, 0, (1920, 1080), 30)
        finally:
            vector.dotted = real
        self.assertEqual(len(out), 5)
        self.assertEqual(len(calls), 1)                                 # (the 5 points: once, not once a round)
        self.assertEqual([self.angle_of(l) for l in out], [0, 1, 2, 3, 4])      # (what changes every round still does)
        self.assertIsNone(r.vmemo)

    def test_pick_point_and_point_count(self):
        eff, pts, inst, end, p = self.walk()
        g, r = eff["graph"], render.Renderer()
        pick = next(n for n, d in g["nodes"].items() if d.get("op") == "pick_point")
        many = next(n for n, d in g["nodes"].items() if d.get("op") == "point_count")
        self.assertEqual(r.number_of(eff, g, many, 0, (1920, 1080), 30), 5.0)
        marks = [pt for lay in r.vector_layers(eff, g, pts, 0, (1920, 1080), 30) for pt in lay.points]
        at = lambda: [tuple(round(v, 3) for v in l.points[0][:2]) for l in r.vector_layers(eff, g, pick, 0, (1920, 1080), 30)]
        g["links"] = [l for l in g["links"] if not (l["to"] == pick and l["socket"] == ng.PARAM + "index")]
        eff["params"][ng.param_key(pick, "index")] = -1                  # (its own number; -1 the last)
        self.assertEqual(at(), [tuple(round(v, 3) for v in marks[-1][:2])])
        eff["params"][ng.param_key(pick, "index")] = 7
        self.assertEqual(at(), [])
        eff["params"][ng.param_key(pick, "wrap")] = True
        self.assertEqual(at(), [tuple(round(v, 3) for v in marks[2][:2])])

    def test_connect_node_needs_points(self):
        eff, node = self.graph("connect")
        self.assertEqual(self.layers(eff, node), [])

    def test_array_node_takes_its_numbers(self):
        eff, node = self.graph("array", **{})
        eff["params"][ng.param_key(node, "count")] = 3
        self.assertEqual(len(self.layers(eff, node)), 3)

    def test_appearance_node_colours(self):
        eff, node = self.graph("appearance")
        eff["params"][ng.param_key(node, "fill_on")] = True
        eff["params"][ng.param_key(node, "fill")] = [1.0, 0.0, 0.0, 1.0]
        self.assertEqual(self.layers(eff, node)[0].fill, (1.0, 0.0, 0.0, 1.0))

    def test_appearance_node_outline(self):
        """外框位置 and 線條端點: 照原本的 leaves what the outline has, the others put their own on it."""
        eff, node = self.graph("appearance")
        was = self.layers(eff, node)[0]
        eff["params"].update({ng.param_key(node, "stroke_on"): True, ng.param_key(node, "width"): 10.0})
        now = self.layers(eff, node)[0]
        self.assertEqual((now.align, now.cap, now.width), (was.align, was.cap, 10.0))
        for (side, align), (name, cap) in zip(ng.STROKE_SIDES, dashes.LINE_CAPS):
            eff["params"].update({ng.param_key(node, "align"): side, ng.param_key(node, "cap"): name})
            now = self.layers(eff, node)[0]
            self.assertEqual((now.align, now.cap), (align, cap))

    def test_the_middle_as_kiaselives_first_scenes_saved_it(self):
        """外框位置 had 居中 there, 置中 in KiaseCut: one name now, a scene saved with the other opens the same."""
        eff, node = self.graph("appearance")
        key = ng.param_key(node, "align")
        eff["params"][key] = "居中"
        ng.migrate(eff["graph"], eff["params"])
        self.assertEqual(eff["params"][key], "置中")
        self.assertEqual(self.layers(eff, node)[0].align, "center")
        eff["params"][key] = {"keys": [[0, "內側"], [1000, "居中"]]}
        ng.migrate(eff["graph"], eff["params"])
        self.assertEqual([k[1] for k in eff["params"][key]["keys"]], ["內側", "置中"])

    def test_line_ends_stay_through_the_nodes_after(self):
        """線條端點 next to 線型, 錨點 and the stroke made a shape (each came from another branch)."""
        path = QPainterPath(QPointF(-50, 0))
        path.lineTo(50, 0)
        lay = vector.Layer(path, None, (1.0, 0.0, 0.0, 1.0), 20.0, anchor=QPointF(3, 4))
        for cap, wide in (("butt", 100.0), ("round", 120.0), ("square", 120.0)):
            now = vector.appearance([lay], cap=cap, align="inside", dash=False)
            self.assertEqual((now[0].cap, now[0].align, now[0].dash, now[0].anchor), (cap, "center", None, QPointF(3, 4)))
            self.assertAlmostEqual(vector.outlined(now, 0.0)[0].path.boundingRect().width(), wide, delta=0.5)
            dashes_on = vector.dashed(now)
            solid = vector.appearance(dashes_on, dash=False)
            for after in (dashes_on, solid, vector.reversed_path(now), vector.trimmed(now, 0.0, 50.0)):
                self.assertEqual((after[0].cap, after[0].anchor), (cap, QPointF(3, 4)))
            self.assertTrue(all(x.anchor == QPointF(3, 4) for x in vector.arrowed(now)))

    def test_line_ends_and_sides_are_drawn(self):
        line = QPainterPath(QPointF(-50, 0))
        line.lineTo(50, 0)
        lay = vector.Layer(line, None, (1.0, 0.0, 0.0, 1.0), 20.0)

        def width(layers):
            im = vector.render(layers, 200, 200)
            xs = [x for x in range(200) if any(im.pixelColor(x, y).alpha() > 128 for y in range(0, 200, 2))]
            return xs[-1] - xs[0] + 1
        self.assertEqual([width(vector.appearance([lay], cap=c)) for c in ("butt", "round", "square")], [100, 120, 120])
        # (it stays with the line through the nodes after it)
        half = vector.trimmed(vector.appearance([lay], cap="round"), 0.0, 50.0)
        self.assertAlmostEqual(width(half), 70, delta=1)
        box = vector.appearance([circle(50.0)], stroke=(0.0, 0.0, 1.0, 1.0), width=10.0)
        self.assertEqual([width(vector.appearance(box, align=a)) for a in ("inside", "center", "outside")], [100, 110, 120])


class DirectionTests(unittest.TestCase):
    """Which way an outline goes at a point of it: a curve's own tangent, not that of the short straight pieces it is walked along."""

    def ring(self, r):
        path = QPainterPath()
        path.addEllipse(QRectF(-r, -r, 2 * r, 2 * r))
        return vector.Layer(path, (1.0, 1.0, 1.0, 1.0), None, 0.0)

    def test_points_on_a_circle(self):
        for r in (5, 50, 600, 3000):
            for n in (4, 7, 12):
                with self.subTest(r=r, n=n):
                    pts = vector.dotted([self.ring(r)], n, 0, 100, 6)[0].points
                    self.assertEqual(len(pts), n)
                    for i, (x, y, way, along) in enumerate(pts):
                        a = math.degrees(math.atan2(y, x))
                        self.assertLess(abs((way - a - 90 + 180) % 360 - 180), 0.1)          # (a curve is not quite a circle)
                        self.assertLess(abs((a - 360 * i / n + 180) % 360 - 180), 0.05)
                        self.assertAlmostEqual(math.hypot(x, y), r, delta=max(0.02, 0.0005 * r))
                        self.assertAlmostEqual(along, i / n, places=6)

    def test_corners_and_straight_lines_stay(self):
        self.assertEqual([round(p[2] % 360, 6) for p in vector.dotted([square(100)], 8, 0, 100, 6)[0].points], [0, 0, 90, 90, 180, 180, 270, 270])
        path = QPainterPath()                               # a straight line that goes on into a quarter of a circle
        path.moveTo(0, 0)
        path.lineTo(1000, 0)
        path.arcTo(QRectF(900, 0, 200, 200), 90, -90)
        pts = vector.dotted([vector.Layer(path, None, (1.0, 1.0, 1.0, 1.0), 2.0)], 12, 0, 100, 4)[0].points
        self.assertEqual([p[2] for p in pts[:10]], [0.0] * 10)
        self.assertAlmostEqual(pts[-1][2], 90.0, places=2)

    def test_handles_on_their_own_points(self):
        """A curve whose handle lies on its end has no slope there to ask for: the way it sets out."""
        path = QPainterPath()
        path.moveTo(0, 0)
        path.cubicTo(0, 0, 100, 100, 100, 100)
        path.lineTo(100, 100)
        path.moveTo(5, 5)                                   # (and nothing after a move is no outline)
        pts = vector.dotted([vector.Layer(path, None, (1.0, 1.0, 1.0, 1.0), 2.0)], 5, 0, 100, 4)[0].points
        self.assertEqual([round(p[2], 3) for p in pts], [45.0] * 5)

    def curve(self, *points):
        path = QPainterPath(QPointF(*points[0]))
        path.cubicTo(*(QPointF(*p) for p in points[1:]))
        return vector.Layer(path, None, (1.0, 1.0, 1.0, 1.0), 2.0)

    def test_one_handle_on_its_point(self):
        out = lambda *q: [p[2] % 360 for p in vector.dotted([self.curve(*q)], 2, 0, 100, 4)[0].points]
        for q, want in (((0, 0), (0, 0), (0, 10), (10, 10)), (90, 0)), (((0, 0), (0, 10), (10, 10), (10, 10)), (90, 0)):
            for got, way in zip(out(*q), want):
                self.assertAlmostEqual((got - way + 180) % 360 - 180, 0.0, places=2)

    def test_a_cusp(self):
        """It comes in upward and goes out downward: a point on its tip goes one of these ways, not across."""
        ways = [p[2] for p in vector.dotted([self.curve((0, 0), (100, 100), (0, 100), (100, 0))], 9, 0, 100, 4)[0].points]
        self.assertGreater(abs(math.sin(math.radians(ways[4]))), 0.9)

    def test_nothing_to_walk_along(self):
        nan, inf = float("nan"), float("inf")
        for bad in (nan, inf):
            path = QPainterPath()
            path.addEllipse(QRectF(-5, -5, 10, 10))
            lay = vector.moved([vector.Layer(path, (1.0, 1.0, 1.0, 1.0), None, 0.0)], bad, 1)
            self.assertEqual(vector.dotted(lay, 4, 0, 100, 6), [])
            self.assertEqual(vector.bent([line(0, 100)], lay), [])
        self.assertEqual(vector.dotted([self.ring(0.02)], 4, 0, 100, 6), [])
        self.assertEqual(vector.dotted([vector.Layer(QPainterPath(), None, (1.0, 1.0, 1.0, 1.0), 2.0)], 4, 0, 100, 6), [])

    def test_hairs_point_nowhere(self):
        path = QPainterPath()
        path.cubicTo(0, 0.001, 0, 0.002, 0, 0.003)
        path.lineTo(0.03, 0.03)
        path.lineTo(100, 0.03)
        self.assertAlmostEqual(vector.dotted([vector.Layer(path, None, (1.0, 1.0, 1.0, 1.0), 2.0)], 2, 0, 100, 4)[0].points[0][2], 0.0, places=6)

    def test_a_closed_outline_that_begins_with_hairs_is_closed(self):
        """A square whose first corner is rounded by lines too short to count: together they are longer than a gap may be."""
        path = QPainterPath(QPointF(0, 1))
        for i in range(1, 41):
            a = math.radians(180 + 90 * i / 40)
            path.lineTo(1 + math.cos(a), 1 + math.sin(a))
        for x, y in ((100, 0), (100, 100), (0, 100)):
            path.lineTo(x, y)
        path.closeSubpath()
        pts = vector.dotted([vector.Layer(path, (1.0, 1.0, 1.0, 1.0), None, 0.0)], 4, 0, 100, 6)[0].points
        self.assertEqual([round(p[3], 6) for p in pts], [0.0, 0.25, 0.5, 0.75])
        corner = QPainterPath()
        corner.addRoundedRect(QRectF(0, 0, 100, 60), 1, 1)
        for k in (1.0, 0.1, 0.05):
            small = [vector.Layer(corner, (1.0, 1.0, 1.0, 1.0), None, 0.0).mapped(QTransform.fromScale(k, k))]
            self.assertEqual([round(p[3], 6) for p in vector.dotted(small, 4, 0, 100, 6)[0].points], [0.0, 0.25, 0.5, 0.75])

    def test_bent_along_the_first_of_equal_outlines(self):
        for shift in range(0, 3000, 37):
            path = QPainterPath()
            for i in range(4):
                path.addEllipse(QRectF(shift / 7 + 300 * i, 0, 200, 200))
            box = vector.bent([line(0, 100)], [vector.Layer(path, (1.0, 1.0, 1.0, 1.0), None, 0.0)])[0].path.boundingRect()
            self.assertAlmostEqual(box.left(), shift / 7, delta=0.5)

    def test_bent_round_a_circle(self):
        """沿路徑變形: what is 20 px beside the outline is straight across from it."""
        beside = vector.bent([line(0, 100)], [self.ring(600)], shift=20.0)[0].path.elementAt(0)
        self.assertAlmostEqual(abs(600 - beside.x), 20.0, delta=0.01)
        self.assertAlmostEqual(beside.y, 0.0, delta=0.01)


if __name__ == "__main__":
    unittest.main()


def circle(r=100.0, colour=(1.0, 0.0, 0.0, 1.0), x=0.0):
    p = QPainterPath()
    p.addEllipse(QRectF(x - r, -r, 2 * r, 2 * r))
    return vector.Layer(p, colour)


class IllustratorNodeTests(unittest.TestCase):
    """The nodes after Illustrator's: 增加錨點, 平滑路徑, 鋸齒狀, 彎曲變形效果, 自由扭曲, 混合形狀, 形狀補間, 塗鴉, 虛線外框, 箭頭端點, 螺旋線, 路徑管理員."""
    graph = NodeTests.graph
    layers = NodeTests.layers

    def anchors(self, lay):
        return sum(len(pts) for pts, _h, _c in vector._anchors(lay.path))

    def test_add_anchor_points_doubles_them_and_keeps_the_shape(self):
        sq = vector.Layer(square().path, (1.0, 1.0, 1.0, 1.0))
        out = vector.subdivided([sq], 2)[0]
        self.assertEqual(self.anchors(out), 16)
        self.assertEqual(out.path.boundingRect(), sq.path.boundingRect())
        flower = vector.bulged([out], 60.0)[0]
        self.assertGreater(self.anchors(flower), 4)

    def test_smooth_rounds_a_square(self):
        sq = vector.Layer(square().path, (1.0, 1.0, 1.0, 1.0))
        out = vector.smoothed([sq], 100.0)[0]
        self.assertGreater(out.path.boundingRect().width(), 101.0)        # (a curve through the corners: the sides bulge)
        self.assertTrue(out.path.contains(QPointF(50.0, 50.0)))
        self.assertEqual(vector.smoothed([sq], 0.0)[0].path.boundingRect(), sq.path.boundingRect())

    def test_zigzag_goes_out_and_in(self):
        out = vector.zigzagged([circle()], 10.0, 0, 30.0)[0]
        r = out.path.boundingRect()
        self.assertGreater(r.width(), 205.0)
        self.assertGreater(self.anchors(out), 15)
        moved = vector.zigzagged([circle()], 10.0, 0, 30.0, phase=50.0)[0]
        self.assertNotEqual(vector.signature([out]), vector.signature([moved]))

    def test_every_warp_bends_and_zero_does_nothing(self):
        lay = vector.Layer(square(200.0).path, (1.0, 1.0, 1.0, 1.0))
        before = vector.signature([lay])
        for style in vector.WARPS:
            out = vector.warped([lay], style, 50.0)
            self.assertNotEqual(vector.signature(out), before, style)
        self.assertEqual(vector.warped([lay], "弧形", 0.0), [lay])
        self.assertEqual(tuple(ng.WARPS), vector.WARPS)

    def test_flag_phase_moves_the_wave(self):
        lay = vector.Layer(square(200.0).path, (1.0, 1.0, 1.0, 1.0))
        a, b = vector.warped([lay], "旗形", 50.0, phase=0.0), vector.warped([lay], "旗形", 50.0, phase=90.0)
        self.assertNotEqual(vector.signature(a), vector.signature(b))

    def test_free_distort_moves_the_corners(self):
        lay = vector.Layer(square(100.0).path, (1.0, 1.0, 1.0, 1.0))
        out = vector.free_distorted([lay], (-50.0, -20.0), (0.0, 0.0), (30.0, 0.0), (0.0, 0.0))[0]
        r = out.path.boundingRect()
        self.assertAlmostEqual(r.left(), -50.0, delta=0.5)
        self.assertAlmostEqual(r.top(), -20.0, delta=0.5)
        self.assertAlmostEqual(r.right(), 130.0, delta=0.5)

    def test_blend_makes_the_steps_between(self):
        a, b = [circle(20.0, (1.0, 0.0, 0.0, 1.0), -200.0)], [vector.Layer(square(80.0).path, (0.0, 0.0, 1.0, 1.0))]
        out = vector.blended(a, b, 3)
        self.assertEqual(len(out), 5)
        mid = out[2]
        self.assertAlmostEqual(mid.fill[0], 0.5, delta=0.01)
        xs = [l.path.boundingRect().center().x() for l in out]
        self.assertEqual(xs, sorted(xs))
        self.assertEqual(len(vector.blended(a, b, 3, ends=False)), 3)

    def test_morph_ends_are_the_shapes(self):
        a, b = [circle()], [vector.Layer(square(80.0).path, (0.0, 0.0, 1.0, 1.0))]
        self.assertIs(vector.morphed(a, b, 0.0)[0], a[0])
        self.assertIs(vector.morphed(a, b, 100.0)[0], b[0])
        half = vector.morphed(a, b, 50.0)[0]
        self.assertAlmostEqual(half.fill[2], 0.5, delta=0.01)

    def test_blend_and_morph_nodes_take_two_inputs(self):
        for op in ("blend", "morph"):
            eff, node = self.graph(op)
            self.assertIn(op, ng.DUAL_OPS)
            self.assertEqual([lab for sock, lab in ng.sockets(eff["graph"]["nodes"][node]) if not sock.startswith(ng.PARAM)], ["起點形狀", "終點形狀"])
            self.assertTrue(self.layers(eff, node))                        # (one input: it as it is)

    def test_scribble_fills_with_strokes(self):
        out = vector.scribbled([circle(100.0)], 30.0, 10.0, 2.0)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].fill, (1.0, 0.0, 0.0, 1.0))
        area = vector.measure(out, "area")
        self.assertGreater(area, 1000.0)
        self.assertLess(area, 3.1416 * 100 * 100 * 0.6)                   # (strokes, not the whole disc)
        boil = vector.scribbled([circle(100.0)], 30.0, 10.0, 2.0, phase=0.5)
        self.assertNotEqual(vector.signature(out), vector.signature(boil))

    def test_dash_gives_a_dashed_stroke(self):
        out = vector.dashed([circle()], 20.0, 10.0, 5.0, "dot")[0]
        self.assertEqual((out.fill, out.stroke, out.width), (None, (1.0, 0.0, 0.0, 1.0), 4.0))
        self.assertEqual((out.dash.style, out.dash.length, out.dash.gap, out.dash.offset), ("dot", 20.0, 10.0, 5.0))
        eff, node = self.graph("dash", style="點劃線")
        self.assertEqual(self.layers(eff, node)[0].dash.style, "dashdot")

    def test_arrowheads_on_open_lines_only(self):
        out = vector.arrowed([line(0.0, 200.0)], "圓點", "三角", 100.0)
        self.assertEqual(len(out), 2)
        head = out[1].path.boundingRect()
        self.assertAlmostEqual(head.right(), 200.0, delta=0.5)
        self.assertAlmostEqual(head.left(), 0.0, delta=0.5)               # (the dot at the start: its tip at the line's end too)
        body = out[0].path.boundingRect()
        self.assertLess(body.right(), 200.0)                              # (the line pulled back at both ends)
        self.assertGreater(body.left(), 0.0)
        self.assertEqual(len(vector.arrowed([circle()], "三角", "三角")), 1)

    def test_spiral_node_needs_no_input(self):
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        node = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "spiral"})
        eff["params"][ng.param_key(node, "outer")] = 200.0
        out = self.layers(eff, node)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0].path.boundingRect().width(), 400.0, delta=20.0)
        self.assertEqual(ng.vecop_items(eff["graph"]["nodes"][node]), [])

    def test_pathfinder(self):
        three = [circle(100.0, (1.0, 0.0, 0.0, 1.0), -60.0), circle(100.0, (0.0, 1.0, 0.0, 1.0), 60.0)]
        area = lambda ls: sum(vector.measure([l], "area") for l in ls)
        whole = vector.measure(vector.combine("union", [[three[0]], [three[1]]]), "area")
        divided = vector.pathfinder(three, "divide")
        self.assertEqual(len(divided), 3)
        self.assertAlmostEqual(area(divided), whole, delta=whole * 0.01)
        trimmed = vector.pathfinder(three, "trim")
        self.assertEqual(len(trimmed), 2)
        self.assertAlmostEqual(area(trimmed), whole, delta=whole * 0.01)
        crop = vector.pathfinder(three, "crop")
        self.assertEqual([l.fill for l in crop], [(1.0, 0.0, 0.0, 1.0)])
        self.assertEqual(vector.pathfinder(three, "minus_back")[0].fill, (0.0, 1.0, 0.0, 1.0))
        self.assertEqual(vector.pathfinder(three, "minus_front")[0].fill, (1.0, 0.0, 0.0, 1.0))
        same = [circle(100.0, (1.0, 0.0, 0.0, 1.0), -60.0), circle(100.0, (1.0, 0.0, 0.0, 1.0), 60.0)]
        self.assertEqual(len(vector.pathfinder(same, "merge")), 1)
        self.assertEqual(tuple(n for n, _ in vector.PATHFINDERS), ng.PATHFINDERS)

    def test_new_presets_make_layers(self):
        for key in ("scribble", "dashed", "arc", "flag", "fisheye", "gear", "cushion", "petals"):
            self.assertIn(key, [k for k, _n, _c in fx.PATH_PRESETS])


def ring(way=1):
    """A disc with a hole, both drawn the same way round (odd-even: as an SVG's or a built-in shape's)."""
    p = QPainterPath()
    p.addEllipse(QRectF(-100, -100, 200, 200))
    p.addEllipse(QRectF(-50, -50, 100, 100))
    return vector.Layer(p, (1.0, 0.0, 0.0, 1.0))


def ink(layers, w=700, h=700):
    """How much of the picture of the layers is painted, px, and its box from the middle."""
    import numpy as np
    im = vector.render(layers, w, h)
    a = np.frombuffer(im.constBits(), np.uint8).reshape(h, w, 4)[..., 3]
    ys, xs = np.nonzero(a > 127)
    return len(xs), (xs.min() - w / 2, ys.min() - h / 2, xs.max() + 1 - w / 2, ys.max() + 1 - h / 2) if len(xs) else None


class KeptTests(unittest.TestCase):
    """What a path node must not lose: the points of 沿路徑取點, holes, the 錨點, how a stroke looked."""
    DEFORM = ("noise", "wave", "twist", "bulge", "warp", "freedistort", "movepoints", "random", "stagger", "reverse", "round", "subdivide", "offset")

    def points(self):
        lay = vector.Layer(square(200.0).path, (1.0, 1.0, 1.0, 1.0), anchor=QPointF(3.0, 4.0))
        return vector.gridded([lay], 40.0, 40.0, 10.0)

    def run_op(self, op, layers, **values):
        params = {p.name: p.default for p in ng.vecop_def({"type": "source", "kind": "vector", "op": op}).params}
        params.update(values)
        return render.Renderer.path_effect(op, lambda name, d=None: params.get(name, d), 0, layers)

    def test_points_go_through_and_stay_on_their_dots(self):
        base = self.points()
        star = [vector.Layer(square(10.0).path, (1.0, 1.0, 1.0, 1.0))]
        for op in self.DEFORM:
            out = self.run_op(op, base, **({"tl": [-60.0, -60.0]} if op == "freedistort" else {"offset": [30.0, 5.0]} if op == "movepoints" else {}))
            self.assertEqual(len(vector.instanced(out, star)), len(base[0].points), op)
            for lay in out:
                for dot, pt in zip(vector._subpaths(lay.path), lay.points):
                    c = dot.boundingRect().center()
                    self.assertLess(abs(c.x() - pt[0]) + abs(c.y() - pt[1]), 0.6, op)

    def test_points_are_moved(self):
        base = self.points()
        for op, values in (("noise", {"amount": 30.0}), ("wave", {"amplitude": 20.0}), ("twist", {}), ("bulge", {}), ("warp", {}),
                           ("freedistort", {"tl": [-60.0, -60.0]}), ("movepoints", {"offset": [30.0, 5.0]})):
            out = self.run_op(op, base, **values)[0].points
            self.assertGreater(max(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(out, base[0].points)), 3.0, op)

    def test_a_twist_turns_the_points(self):
        out = vector.twisted(self.points(), 90.0)[0].points
        mid = min(out, key=lambda p: (p[0] - 100) ** 2 + (p[1] - 100) ** 2)
        self.assertAlmostEqual(mid[2] % 360, 90.0, delta=3.0)

    def test_reverse_turns_the_points_round(self):
        base = vector.dotted([line(0.0, 100.0)], 3, 0.0, 100.0, 6.0)
        out = vector.reversed_path(base)[0].points
        self.assertEqual([(round(p[0]), round(p[2]) % 360, round(p[3], 2)) for p in out], [(100, 180, 0.0), (50, 180, 0.5), (0, 180, 1.0)])

    def test_dragged_point(self):
        base = vector.dotted([line(0.0, 100.0)], 3, 0.0, 100.0, 6.0)
        out = vector.moved_points(base, edits=[[0, 1, 0, 5.0, 40.0]])[0].points
        self.assertEqual([(round(p[0]), round(p[1])) for p in out], [(0, 0), (55, 40), (100, 0)])

    def test_offset_keeps_the_hole(self):
        import math
        for d in (10.0, -10.0):
            got, _box = ink(vector.offset_path([ring()], d))
            self.assertAlmostEqual(got, math.pi * ((100 + d) ** 2 - (50 - d) ** 2), delta=250)

    def test_the_anchor_stays(self):
        lay = vector.Layer(square().path, (1.0, 1.0, 1.0, 1.0), anchor=QPointF(3.0, 4.0))
        opened = line(0.0, 200.0)
        opened.anchor = QPointF(3.0, 4.0)
        for op in ng.MORE_OPS:
            if op in ("measure", "iteration", "loop_in", "loop_out", "for_in", "for_out", "point_count", "pick_point", "connect", "mirror", "array", "iterate"):
                continue                                               # (no outline of their own, or copies: each has its anchor moved with it)
            out = self.run_op(op, [lay if op != "arrow" else opened])
            self.assertTrue(out, op)
            for l in out:
                self.assertIsNotNone(l.anchor, op)

    def test_a_stroke_made_a_shape_looks_the_same(self):
        dash = vector.dashes.Dash("dash", 24, 16, 0, "butt")
        for align in ("inside", "center", "outside"):
            for d in (None, dash):
                lay = vector.Layer(square(200.0).path.translated(-100, -100), None, (1.0, 0.0, 0.0, 1.0), 20.0, "miter", align, d)
                (a, box_a), (b, box_b) = ink([lay]), ink(vector.outlined([lay], 0.0))
                self.assertAlmostEqual(a, b, delta=a * 0.01, msg=(align, d))
                self.assertEqual(box_a, box_b, (align, d))

    def test_appearance_sets_the_side_and_the_line(self):
        lay = vector.Layer(square(200.0).path.translated(-100, -100), None, (1.0, 0.0, 0.0, 1.0), 20.0, "miter", "inside")
        for name, reach in (("內側", 100.0), ("置中", 110.0), ("外側", 120.0), (ng.KEEP_JOIN, 100.0)):
            self.assertEqual(ink(self.run_op("appearance", [lay], align=name))[1], (-reach, -reach, reach, reach), name)
        self.assertIsNone(self.run_op("appearance", [lay])[0].dash)
        dashed = self.run_op("appearance", [lay], line="虛線", dash_len=30.0, dash_gap=10.0, dash_offset=5.0, dash_round=False)
        self.assertEqual(dashed[0].dash.key(), ("dash", 30.0, 10.0, 5.0, "butt"))
        self.assertLess(ink(dashed)[0], ink([lay])[0] * 0.9)
        self.assertEqual(self.run_op("appearance", dashed)[0].dash, dashed[0].dash)          # (照原本的)
        self.assertIsNone(self.run_op("appearance", dashed, line=ng.SOLID)[0].dash)
        self.assertEqual(self.run_op("appearance", [lay], line="點線")[0].dash.style, "dot")
        for name in ("內側", "外側"):                          # (an open line has no inside: it stays in the middle, not gone)
            self.assertEqual(ink(self.run_op("appearance", [line(0.0, 200.0)], align=name)), ink([line(0.0, 200.0)]), name)

    def test_flat(self):
        lay = vector.Layer(square(200.0).path.translated(-100, -100), (1.0, 1.0, 1.0, 1.0), (1.0, 0.0, 0.0, 1.0), 20.0)
        both = vector.outlined([lay], 0.0, keep_fill=True)
        self.assertEqual([(l.fill, l.stroke) for l in both], [((1.0, 1.0, 1.0, 1.0), None), ((1.0, 0.0, 0.0, 1.0), None)])
        one = vector.pathfinder(both, "unite")
        self.assertEqual(len(one), 1)
        self.assertEqual(ink(one)[0], ink([lay])[0])
        self.assertEqual(len(vector._subpaths(one[0].path)), 1)

    def test_smooth_leaves_what_is_smooth(self):
        self.assertAlmostEqual(ink(vector.smoothed([ring()], 100.0))[0], ink([ring()])[0], delta=30)
        s = QPainterPath(QPointF(-100, 0))
        s.cubicTo(-50, -90, 50, 90, 100, 0)
        lay = vector.Layer(s, None, (1.0, 0.0, 0.0, 1.0), 6.0)
        self.assertEqual(vector.smoothed([lay], 100.0)[0].path.boundingRect(), s.boundingRect())


class TileTests(unittest.TestCase):
    graph = NodeTests.graph
    layers = NodeTests.layers
    WHITE = (1.0, 1.0, 1.0, 1.0)

    def tile(self, w=40.0, h=20.0):
        p = QPainterPath()
        p.addRect(QRectF(-w / 2, -h / 2, w, h))
        return [vector.Layer(p, self.WHITE)]

    def area(self, w=300.0, h=200.0, x=50.0, y=-30.0):
        p = QPainterPath()
        p.addRect(QRectF(x - w / 2, y - h / 2, w, h))
        return [vector.Layer(p, self.WHITE)]

    def test_columns_and_rows_about_the_pattern(self):
        out = vector.tiled(self.tile(), None, "grid", 3, 2, (10.0, 5.0))
        self.assertEqual(len(out), 6)
        b = vector.bounds(out)
        self.assertEqual((b.left(), b.top(), b.width(), b.height()), (-70.0, -22.5, 140.0, 45.0))

    def test_every_layout_covers_the_area_without_a_hole(self):
        for name, layout in vector.TILINGS:
            if layout.startswith("hex") or layout == "triangle":
                continue
            for angle, slide in ((0.0, (0.0, 0.0)), (33.0, (1234.5, -987.0))):
                got, box = ink(vector.tiled(self.tile(), self.area(), layout, angle=angle, slide=slide))
                self.assertAlmostEqual(got, 300 * 200, delta=600, msg=(name, angle))
                self.assertEqual(box, (-100.0, -130.0, 200.0, 70.0), (name, angle))

    def test_hexagons_and_triangles_fit_together(self):
        import math
        from PySide6.QtGui import QPolygonF
        r = 30.0
        for layout, corners in (("hex_row", [(math.sin(k * math.pi / 3) * r, math.cos(k * math.pi / 3) * r) for k in range(6)]),
                                ("hex_col", [(math.cos(k * math.pi / 3) * r, math.sin(k * math.pi / 3) * r) for k in range(6)]),
                                ("triangle", [(-30.0, 25.0), (30.0, 25.0), (0.0, -25.0)])):
            p = QPainterPath()
            p.addPolygon(QPolygonF([QPointF(*c) for c in corners]))
            p.closeSubpath()
            out = vector.tiled([vector.Layer(p, self.WHITE)], self.area(), layout)
            got = sum(vector.measure([l], "area") for l in out)
            self.assertAlmostEqual(got, 300 * 200, delta=300, msg=layout)                    # (no gaps...)
            self.assertAlmostEqual(ink(out)[0], 300 * 200, delta=600, msg=layout)            # (...and none over another)

    def test_the_cutter_cuts_as_the_boolean_does(self):
        from kiasecut import pathops
        import math
        area = vector.combine_paths("subtract", [ring().path, square(60.0).path])
        cutter = pathops.Cutter(area)
        for k in range(24):
            p = QPainterPath()
            p.addEllipse(QPointF(math.cos(k) * 5 * k, math.sin(k) * 5 * k), 30.0, 12.0)
            for op in ("intersect", "subtract"):
                self.assertAlmostEqual(vector._area(cutter.cut(op, p)), vector._area(vector.combine_paths(op, [p, area])), delta=0.5, msg=(k, op))

    def test_the_edge(self):
        whole = vector.tiled(self.tile(), self.area(), edge="whole")
        box = vector.bounds(self.area()).adjusted(-0.01, -0.01, 0.01, 0.01)
        self.assertTrue(whole)
        self.assertTrue(all(box.contains(l.path.boundingRect()) for l in whole))
        touch = vector.tiled(self.tile(), self.area(), edge="touch")
        self.assertGreater(len(touch), len(whole))
        self.assertTrue(all(abs(l.path.boundingRect().width() - 40.0) < 1e-6 for l in touch))

    def test_a_stroke_is_cut_without_a_line_along_the_cut(self):
        out = vector.tiled([line(-50.0, 50.0)], self.area(), gap=(0.0, 40.0))
        self.assertTrue(out)
        b = ink(out)[1]
        self.assertEqual((b[0], b[2]), (-100.0, 200.0))
        self.assertTrue(all(l.path.boundingRect().height() <= 4.01 for l in out if not l.stroke))

    def test_points_are_tiled_as_points(self):
        out = vector.tiled(vector.dotted([line(0.0, 30.0)], 2, 0.0, 100.0, 6.0), self.area(), gap=(10.0, 10.0))
        pts = [p for l in out for p in l.points]
        self.assertGreater(len(pts), 50)
        self.assertTrue(all(-100 <= p[0] <= 200 and -130 <= p[1] <= 70 for p in pts))

    def test_flip_turn_and_no_more_than_the_most(self):
        tri = QPainterPath()
        tri.moveTo(0, 0)
        tri.lineTo(40, 0)
        tri.lineTo(0, 20)
        tri.closeSubpath()
        lay = [vector.Layer(tri, self.WHITE)]
        plain = vector.signature(vector.tiled(lay, None, "grid", 4, 4))
        for kw in ({"flip": "x"}, {"flip": "y"}, {"flip": "xy"}, {"turn": 15.0}, {"scale": 50.0}, {"slide": (5.0, 0.0)}):
            self.assertNotEqual(vector.signature(vector.tiled(lay, None, "grid", 4, 4, **kw)), plain, kw)
        self.assertLessEqual(len(vector.tiled(self.tile(0.5, 0.5), self.area())), vector.MAX_COPIES)
        self.assertLessEqual(len(vector.tiled(lay, None, "grid", 1000, 1000)), vector.MAX_COPIES)
        self.assertEqual(vector.tiled(lay, []), [])
        self.assertEqual(vector.tiled([], self.area()), [])

    def test_the_node(self):
        eff, node = self.graph("tile", layout="磚塊（橫排錯開）", scale=10.0)
        self.assertEqual([lab for sock, lab in ng.sockets(eff["graph"]["nodes"][node]) if not sock.startswith(ng.PARAM)], ["圖案", "鋪滿的範圍"])
        self.assertEqual(len(self.layers(eff, node)), 25)                 # (no area: 5 x 5)
        shape = next(l["from"] for l in eff["graph"]["links"] if l["to"] == node)
        ng.connect(eff["graph"], shape, node, "v2")
        out = self.layers(eff, node)
        self.assertGreater(len(out), 90)
        whole = self.layers(eff, shape)[0].path.boundingRect()
        b = vector.bounds(out)
        self.assertAlmostEqual(b.width(), whole.width(), delta=0.5)
        self.assertAlmostEqual(b.height(), whole.height(), delta=0.5)

    def test_choices_are_the_same_on_both_sides(self):
        self.assertEqual(ng.TILINGS, tuple(n for n, _k in vector.TILINGS))
        self.assertEqual(ng.TILE_FLIPS, tuple(n for n, _k in vector.TILE_FLIPS))
        self.assertEqual(ng.TILE_EDGES, tuple(n for n, _k in vector.TILE_EDGES))
