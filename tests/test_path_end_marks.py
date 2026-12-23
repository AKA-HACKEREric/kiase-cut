"""箭頭端點 on a pen path clip (not a node): 起點端點 / 終點端點 and their sizes, drawn on the ends of its open parts; the inspector's
lists show each mark."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, dashes, edit, render, svgimage, vector  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def pen(closed=False, **fields):
    nodes = [[0, 100, 0, 0, 0, 0], [300, 100, 0, 0, 0, 0]] + ([[150, 0, 0, 0, 0, 0]] if closed else [])
    p, _c = assets.path_params([{"nodes": nodes, "closed": closed}])
    p.update(stroke_on=True, stroke=6, stroke_color="#ff0000", stroke_align="center", **fields)
    return assets.at(assets.normalize(p), 0)


def ink_columns(q):
    """The x range (px of the picture) where something is drawn."""
    pad = assets.overflow(q)
    im = svgimage.raster_text(assets.svg(q), q["w"] + 2 * pad, q["h"] + 2 * pad)
    xs = [x for x in range(im.width()) if any(im.pixelColor(x, y).alpha() > 0 for y in range(im.height()))]
    return min(xs), max(xs), im


class EndMarkTests(unittest.TestCase):
    def test_fields_exist_on_pen_paths_only(self):
        q = pen()
        self.assertEqual((q["stroke_start"], q["stroke_end"], q["stroke_start_size"], q["stroke_end_size"]), ("none", "none", 100, 100))
        self.assertNotIn("stroke_end", assets.FIELDS["rect"])
        self.assertEqual(q["stroke_line_cap"], "butt")                      # (a path made before there was the setting: as it was)
        self.assertNotIn("stroke_line_cap", assets.FIELDS["rect"])
        self.assertEqual(assets.normalize(dict(pen(), stroke_end="nonsense"))["stroke_end"], "none")

    def test_every_mark_draws_and_needs_room(self):
        plain = pen()
        self.assertFalse(assets.has_marks(plain))
        for _name, key in dashes.MARKERS[1:]:
            q = pen(stroke_end=key)
            self.assertTrue(assets.has_marks(q), key)
            self.assertGreater(assets.svg(q).count("<path"), assets.svg(plain).count("<path"), key)
            self.assertGreater(assets.overflow(q), assets.overflow(plain), key)

    def test_a_triangle_is_wider_than_the_line_at_its_end(self):
        _l, _r, im = ink_columns(pen(stroke_end="triangle"))
        x = im.width() - int(assets.overflow(pen(stroke_end="triangle"))) - 20      # (20 px back from the tip)
        rows = [y for y in range(im.height()) if im.pixelColor(x, y).alpha() > 128]
        self.assertGreater(len(rows), 12)                                   # (the line is 6 px; the head there 20 across)

    def test_size_and_start(self):
        small, big = pen(stroke_end="dot", stroke_end_size=50), pen(stroke_end="dot", stroke_end_size=300)
        self.assertGreater(assets.overflow(big), assets.overflow(small))
        body, heads = vector.ends_of(vector.parse_d(assets.outline_d(pen(), 300, 100)), "dot", "none", 100, 100, 6.0)
        self.assertLess(heads.boundingRect().right(), 30.0)                 # (at the start only)

    def test_closed_paths_get_none(self):
        q = pen(closed=True, stroke_end="triangle", fill=False)
        body, heads = vector.ends_of(vector.parse_d(assets.outline_d(q, q["w"], q["h"])), "none", "triangle", 100, 100, 6.0)
        self.assertTrue(heads.isEmpty())

    def test_marks_follow_a_path_effect(self):
        from kiasecut import fx
        p = proj()
        c = edit.find(p, "c1")[1]
        edit.add_effect(p, "c1", fx.PATHFX)
        r = render.Renderer()
        q0, q1 = pen(), pen(stroke_end="triangle")
        plain = r.pathfx_asset(c, q0, q0["w"], q0["h"], q0["w"], q0["h"], 0)
        marked = r.pathfx_asset(c, q1, q1["w"], q1["h"], q1["w"], q1["h"], 0)
        self.assertIsNotNone(plain)
        self.assertGreater(marked[1].height(), plain[1].height())          # (the head is wider than the line)

    def test_line_caps(self):
        """線條端點: flat stops at the point, the others reach half the line's width past it, the square one with its corners."""
        size = lambda q: (lambda a: a[1] - a[0] + 1)(ink_columns(q))        # noqa: E731
        flat, rnd, sq = (dict(pen(stroke_line_cap=c), stroke=40) for c in ("butt", "round", "square"))
        for q, want in ((flat, 300), (rnd, 340), (sq, 340)):
            self.assertAlmostEqual(size(q), want, delta=1)
        corner = lambda q: (lambda l, _r, im: im.pixelColor(l + 2, im.height() // 2 - 17).alpha())(*ink_columns(q))     # noqa: E731
        self.assertEqual((corner(rnd), corner(sq)), (0, 255))
        slanted = dict(sq, join="round", paths=[{"nodes": [[0, 0, 0, 0, 0, 0], [1, 1, 0, 0, 0, 0]], "closed": False}], h=300)
        self.assertAlmostEqual(size(slanted), 300 + 40 * 2 ** .5, delta=1.5)          # (its picture has room for the corners)
        self.assertEqual(assets.svg(pen(closed=True, fill=False)).count("linecap"), 0)
        self.assertNotIn("stroke-linecap=\"square\"", assets.svg(pen(stroke_line_cap="square", stroke_dash="dash")))   # (dashes have their own)

    def test_a_cap_only_where_there_is_no_mark(self):
        q = dict(pen(stroke_line_cap="round", stroke_end="triangle"), stroke=20)
        left, _r, im = ink_columns(q)
        pad = assets.overflow(q)
        self.assertAlmostEqual(left, pad - 10, delta=1)                     # (the free end: round, half the width out)
        plain = ink_columns(dict(q, stroke_line_cap="butt"))
        self.assertAlmostEqual(plain[0], pad, delta=1)
        self.assertEqual(plain[1], _r)                                      # (the marked one: as without)
        mid = im.height() // 2
        row = [im.pixelColor(x, mid).alpha() for x in range(left + 2, left + 40)]
        self.assertGreater(min(row), 250)                                   # (no gap where the cap meets the line)

    def test_caps_go_through_a_path_effect(self):
        from kiasecut import fx
        p = proj()
        c = edit.find(p, "c1")[1]
        edit.add_effect(p, "c1", fx.PATHFX)
        r = render.Renderer()
        q = dict(pen(stroke_line_cap="round"), stroke=40)
        for marks in ({}, {"stroke_end": "triangle"}):
            now = dict(q, **marks)
            im, rect = r.pathfx_asset(c, now, q["w"], q["h"], q["w"], q["h"], 0)
            left = min(x for x in range(im.width()) if im.pixelColor(x, im.height() // 2).alpha() > 128)
            self.assertAlmostEqual(rect.left() + left * rect.width() / im.width(), -170, delta=1.5)

    def test_node_menu_and_keys_agree(self):
        from kiasecut import nodegraph as ng
        self.assertEqual(ng.ARROWS, tuple(n for n, _k in dashes.MARKERS))
        self.assertEqual(vector.marker_key("三角"), "triangle")
        self.assertEqual(vector.marker_key("triangle"), "triangle")
        self.assertEqual(vector.marker_key("?"), "none")


class InspectorTests(unittest.TestCase):
    def test_lists_show_each_mark_and_sizes_hide_without_one(self):
        from kiasecut.ui.inspector import Inspector
        p = proj()
        clip = copy.deepcopy(edit.find(p, "c1")[1])
        params, _c = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [300, 100, 0, 0, 0, 0]], "closed": False}])
        clip.update(id="pen1", asset=params)
        ins = Inspector()
        ins.show_clips([clip], 0, 30)
        box = ins.widgets[("asset", "stroke_end")]
        self.assertEqual(box.count(), len(dashes.MARKERS))
        self.assertTrue(all(not box.itemIcon(i).isNull() for i in range(box.count())))
        rows = ins._asset_rows
        self.assertFalse(ins._asset_form.isRowVisible(rows["stroke_end_size"]))
        clip["asset"]["stroke_end"] = "arrow"
        ins.show_clips([clip], 0, 30)
        self.assertTrue(ins._asset_form.isRowVisible(ins._asset_rows["stroke_end_size"]))
        self.assertEqual(ins.widgets[("asset", "stroke_line_cap")].count(), 3)
        self.assertTrue(ins._asset_form.isRowVisible(ins._asset_rows["stroke_line_cap"]))
        clip["asset"]["stroke_dash"] = "dash"
        ins.show_clips([clip], 0, 30)
        self.assertFalse(ins._asset_form.isRowVisible(ins._asset_rows["stroke_line_cap"]))

    def test_the_arrowhead_nodes_menus_show_each_mark(self):
        from kiasecut import nodegraph as ng
        from kiasecut.ui import icons
        d = ng.vecop_def({"type": "source", "kind": "vector", "op": "arrow"})
        start, end = (next(q for q in d.params if q.name == n) for n in ("start", "end"))
        self.assertTrue(all(icons.marker_choice_icon(q, c) is not None for q in (start, end) for c in q.items))
        warp = next(q for q in ng.vecop_def({"type": "source", "kind": "vector", "op": "warp"}).params if q.name == "style")
        self.assertIsNone(icons.marker_choice_icon(warp, warp.items[0]))

    def test_the_node_and_the_effects_panel_draw_them(self):
        from kiasecut import fx
        from kiasecut.ui.node_editor import NodeEditor
        from kiasecut.ui.effects_panel import EffectsPanel
        p = proj()
        c = edit.find(p, "c1")[1]
        c["asset"] = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [300, 100, 0, 0, 0, 0]], "closed": False}])[0]
        eff = edit.add_effect(p, "c1", fx.PATHFX + ":arrow")                  # (a path effect of the one node, as its menu adds it)
        ed = NodeEditor()
        ed.resize(900, 500)
        ed.show()
        ed.show_clip(c)
        APP.processEvents()
        ed.view.viewport().grab()                                          # (draws the node, its menus with their marks)
        panel = EffectsPanel()
        panel.category = "path"
        panel.show_clips([c], 0, 30)
        for end in ("start", "end"):
            box = panel.widgets[("fx:" + eff["id"], "expose." + end)]
            self.assertEqual(box.count(), len(dashes.MARKERS))
            self.assertFalse(box.itemIcon(1).isNull())

    def test_line_fits_every_mark_at_any_width_and_size(self):
        """The line ends square inside the mark it runs into: all one piece (no gap or notch where a ring curves away or a mark sits
        slanted on a bent line), and nothing of the line shows in the hole of a hollow mark."""
        import numpy as np
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPainterPath, QPainterPathStroker, QImage, QPainter, QColor
        line = QPainterPath(QPointF(0, 200))
        line.cubicTo(150, 20, 350, 380, 520, 200)
        for kind in ("ring", "box", "hollow_diamond", "triangle", "swallow", "dot", "square", "diamond"):
            for w in (3.0, 10.0, 34.0, 60.0):
                for pct in (50, 100, 150, 300):
                    s = w * 4 * pct / 100.0
                    if s < w * 2.2 or s > 250:         # (a line wider than its mark cannot fit it; a mark longer than half the line is another matter)
                        continue
                    for start, end in (("none", kind), (kind, "none")):
                        body, heads = vector.ends_of(line, start, end, pct, pct, w)
                        st = QPainterPathStroker()
                        st.setWidth(w)
                        st.setCapStyle(Qt.FlatCap)
                        ink = st.createStroke(body).united(heads)
                        rect = ink.boundingRect().adjusted(-4, -4, 4, 4)
                        im = QImage(int(rect.width()), int(rect.height()), QImage.Format_Grayscale8)
                        im.fill(0)
                        pt = QPainter(im)
                        pt.translate(-rect.left(), -rect.top())
                        pt.fillPath(ink, QColor(255, 255, 255))
                        pt.end()
                        a = np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine())[:, :im.width()] > 127
                        seen = np.zeros_like(a)
                        parts = 0
                        for y, x in zip(*np.nonzero(a)):
                            if seen[y, x]:
                                continue
                            size = 0
                            stack = [(y, x)]
                            seen[y, x] = True
                            while stack:
                                cy, cx = stack.pop()
                                size += 1
                                for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                                    if 0 <= ny < a.shape[0] and 0 <= nx < a.shape[1] and a[ny, nx] and not seen[ny, nx]:
                                        seen[ny, nx] = True
                                        stack.append((ny, nx))
                            parts += size > 6          # (a stray pixel at a sharp tip is not a piece)
                        self.assertEqual(parts, 1, (kind, w, pct, start, end))
                        if kind in ("ring", "box") and s / 2 - w > 4:       # (a hole to look into)
                            c = heads.boundingRect().center()
                            self.assertFalse(a[int(c.y() - rect.top()), int(c.x() - rect.left())], (kind, w, pct, start, end))


if __name__ == "__main__":
    unittest.main()
