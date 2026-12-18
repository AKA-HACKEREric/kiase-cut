"""Handles on the preview for a 移動點 node: one on every point of its path, a drag writes the node's "edits"; for a 自由扭曲 node: one on
each corner of its box, a drag writes that corner's move."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QPainterPath  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, gizmos, nodegraph as ng, render, vector  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def square(side=100.0):
    p = QPainterPath()
    p.addRect(QRectF(0, 0, side, side))
    return vector.Layer(p)


class MoveByHandTests(unittest.TestCase):
    def test_edits_move_the_points_they_name_and_nothing_else(self):
        out = vector.moved_points([square()], 0, 0, edits=[[0, 0, 2, 10.0, -5.0]])[0].path
        pts = [(round(x), round(y)) for x, y in [(out.elementAt(i).x, out.elementAt(i).y) for i in range(4)]]
        self.assertEqual(pts, [(0, 0), (100, 0), (110, 95), (0, 100)])
        out = vector.moved_points([square()], 0, 0, sel=(0.0, 0.0), edits=[[0, 0, 3, 7.0, 0.0]])[0].path     # (the range leaves it, a hand edit does not)
        self.assertEqual((round(out.elementAt(3).x), round(out.elementAt(0).x)), (7, 0))

    def graph(self):
        p = proj()
        eff = edit.add_effect(p, "c1", fx.GRAPH)
        shape = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "shape", "asset": {"key": "shape.rect", "colors": ("#ffffff", "#000000")}})
        eff["sources"][shape].update(cx=0.0, cy=0.0, w=0.2, h=0.2)
        node = edit.add_graph_node(p, "c1", eff["id"], {"type": "source", "kind": "vector", "op": "movepoints"})
        edit.connect_graph(p, "c1", eff["id"], shape, node, "v1")
        return eff, node

    def test_the_node_has_handles_and_a_drag_writes_edits(self):
        eff, node = self.graph()
        self.assertEqual(eff["params"][ng.param_key(node, "edits")], [])
        e = gizmos.node_effect(eff, node)
        self.assertIsNotNone(e)
        hs = gizmos.handles(e, 0, 1920, 1080)
        self.assertEqual(len(hs), 4)
        xs = sorted(round(h["local"][0]) for h in hs)
        self.assertEqual(xs, [-192, -192, 192, 192])                     # (a 384 px wide square: 0.2 of 1920)
        h = hs[0]
        vals = gizmos.dragged(h, (h["local"][0] + 30.0, h["local"][1] + 12.0), 1920, 1080, {})
        self.assertEqual(list(vals), ["edits"])
        self.assertEqual(vals["edits"][0][3:], [30.0, 12.0])
        eff["params"][ng.param_key(node, "edits")] = vals["edits"]
        moved = gizmos.handles(gizmos.node_effect(eff, node), 0, 1920, 1080)
        self.assertEqual(len(moved), 4)
        self.assertAlmostEqual(moved[0]["local"][0], h["local"][0] + 30.0, places=1)
        again = gizmos.dragged(moved[0], (h["local"][0], h["local"][1]), 1920, 1080, {})
        self.assertEqual(again["edits"], [])                              # (dragged back where it was: the edit goes)
        eff["params"][ng.param_key(node, "edits")] = vals["edits"]
        lay = render.Renderer().vector_layers(eff, eff["graph"], node, 0, (1920, 1080), 30)[0]
        corners = [(round(lay.path.elementAt(i).x), round(lay.path.elementAt(i).y)) for i in range(lay.path.elementCount())]
        self.assertIn((round(h["local"][0] + 30.0), round(h["local"][1] + 12.0)), corners)       # (the node drew it where the handle says)

    def test_other_vector_nodes_have_none(self):
        eff, node = self.graph()
        eff["graph"]["nodes"][node]["op"] = "wave"
        self.assertIsNone(gizmos.node_effect(eff, node))


class FreeDistortHandleTests(unittest.TestCase):
    def graph(self):
        eff, node = MoveByHandTests.graph(self)
        eff["graph"]["nodes"][node]["op"] = "freedistort"
        for k in ("tl", "tr", "br", "bl"):
            eff["params"][ng.param_key(node, k)] = [0.0, 0.0]
        return eff, node

    def test_four_corners_and_a_drag_moves_one(self):
        eff, node = self.graph()
        e = gizmos.node_effect(eff, node)
        self.assertEqual(e["filter"], gizmos.VECTOR_FREE)
        hs = gizmos.handles(e, 0, 1920, 1080)
        self.assertEqual([h["id"] for h in hs], ["tl", "tr", "br", "bl"])
        tl = hs[0]
        self.assertEqual((round(tl["local"][0]), round(tl["local"][1])), (-192, -108))
        vals = gizmos.dragged(tl, (tl["local"][0] - 40.0, tl["local"][1] + 10.0), 1920, 1080, {})
        self.assertEqual(vals, {"tl": [-40.0, 10.0]})
        eff["params"][ng.param_key(node, "tl")] = vals["tl"]
        moved = gizmos.handles(gizmos.node_effect(eff, node), 0, 1920, 1080)[0]
        self.assertAlmostEqual(moved["local"][0], tl["local"][0] - 40.0, places=1)
        lay = render.Renderer().vector_layers(eff, eff["graph"], node, 0, (1920, 1080), 30)[0]
        box = lay.path.boundingRect()
        self.assertAlmostEqual(box.left(), tl["local"][0] - 40.0, delta=0.6)   # (the node drew the corner where the handle says)

    def test_a_linked_corner_has_no_handle(self):
        eff, node = self.graph()
        val = ng.add_node(eff["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/vector"})
        eff["graph"]["links"].append({"from": val, "to": node, "socket": ng.PARAM + "br", "out": ""})
        hs = gizmos.handles(gizmos.node_effect(eff, node), 0, 1920, 1080)
        self.assertEqual([h["id"] for h in hs], ["tl", "tr", "bl"])


if __name__ == "__main__":
    unittest.main()
