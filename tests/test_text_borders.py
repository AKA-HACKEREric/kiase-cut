"""A text's outlines: 更多外框 (several, each with its own colour, width, place, corners, soft edge, line style), the first
outline's 轉角 / 柔邊, and the A of the fill colour."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project, textlayout, userlib  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])

BASE = {"content": "Aq4", "size": 9.0, "color": [1.0, 0.8, 0.2], "stroke_on": True, "stroke": 4.0,
        "stroke_color": [0.0, 0.0, 1.0], "stroke_align": "outside", "font_path": project.DEFAULT_FONT}


def render(**kw):
    return np.asarray(textlayout.render({**BASE, **kw}, 1.0, 1080)).astype(int)


def count(a, rgb, tol=30):
    return int(((np.abs(a[..., :3] - rgb).max(axis=2) < tol) & (a[..., 3] > 200)).sum())


class Borders(unittest.TestCase):
    def test_a_text_as_before_is_drawn_as_before(self):
        a = render()
        b = render(borders=[], stroke_join="round", stroke_feather=0.0)
        self.assertTrue((a == b).all())
        self.assertGreater(count(a, (0, 0, 255)), 100)                  # (the blue outline is there)

    def test_more_borders_are_drawn_each_in_its_colour_the_first_on_top(self):
        one = render()
        two = render(borders=[{"color": [1.0, 0.0, 0.0, 1.0], "width": 10.0, "align": "outside"}])
        self.assertEqual(one.shape[0] < two.shape[0] or one.shape[1] < two.shape[1], True)     # (room for the wider one)
        self.assertGreater(count(two, (255, 0, 0)), 200)
        self.assertGreater(count(two, (0, 0, 255)), 100)                  # (the first one still on top of it)
        self.assertGreater(count(two, (0, 0, 255)), count(two, (255, 0, 0)) // 10)

    def test_the_order_in_the_list_is_the_order_on_top(self):
        big, small = {"color": [1.0, 0.0, 0.0, 1.0], "width": 12.0}, {"color": [0.0, 1.0, 0.0, 1.0], "width": 6.0}
        a = render(stroke_on=False, borders=[small, big])               # (the small one on top: both show)
        b = render(stroke_on=False, borders=[big, small])               # (the big one on top: it hides the small one)
        self.assertGreater(count(a, (0, 255, 0)), 100)
        self.assertEqual(count(b, (0, 255, 0)), 0)

    def test_a_border_that_is_off_or_has_no_width_is_not_drawn(self):
        plain = render()
        self.assertTrue((render(borders=[{"on": False, "width": 9.0}]) == plain).all())
        self.assertTrue((render(borders=[{"width": 0.0}]) == plain).all())

    def test_below_the_fill(self):
        over = render(stroke_on=False, borders=[{"color": [1.0, 0.0, 0.0, 1.0], "width": 8.0, "align": "center"}])
        under = render(stroke_on=False, borders=[{"color": [1.0, 0.0, 0.0, 1.0], "width": 8.0, "align": "center", "below": True}])
        self.assertGreater(count(over, (255, 0, 0)), count(under, (255, 0, 0)) + 50)       # (the fill covers half of it)

    def test_corners(self):
        def covered(join):
            return render(stroke_join=join, stroke=12.0)[..., 3].sum()
        round_, miter, bevel = covered("round"), covered("miter"), covered("bevel")
        self.assertGreater(miter, round_)                               # (a square brush reaches the corners)
        self.assertGreater(round_, bevel * 0.95)
        self.assertNotEqual(bevel, round_)

    def test_the_soft_edge_fades(self):
        hard = render(stroke_align="outside")[..., 3]
        soft = render(stroke_align="outside", stroke_feather=3.0)[..., 3]
        mid = lambda a: int(((a > 20) & (a < 235)).sum())
        self.assertGreater(mid(soft), mid(hard) * 2)

    def test_the_square_and_octagon_brushes(self):
        a = np.zeros((9, 9), np.uint8)
        a[4, 4] = 255
        sq = textlayout._grow(a, 2, "miter")
        self.assertEqual(int((sq > 0).sum()), 25)
        self.assertTrue((sq[2:7, 2:7] == 255).all())
        octo = textlayout._grow(a, 3, "bevel")
        self.assertGreater(int((octo > 0).sum()), 25)
        self.assertEqual(int(octo[4, 1]), 255)                          # (reaches 3 px straight out)
        self.assertEqual(int(octo[1, 1]), 0)                            # (and not into the corner of the square)

    def test_clean_borders_trusts_nothing(self):
        got = textlayout.clean_borders([{"width": float("nan"), "align": "elsewhere", "color": [2, -1], "dash": 5}, "x", 3] * 8)
        self.assertEqual(len(got), 3)                                   # (the ones that are dicts, of the first MAX_BORDERS)
        self.assertEqual(len(textlayout.clean_borders([{}] * 20)), textlayout.MAX_BORDERS)
        b = got[0]
        self.assertEqual((b["width"], b["align"], b["dash"]), (2.0, "outside", "solid"))
        self.assertEqual(b["color"], [1.0, 0.0, 0.0, 1.0])
        self.assertEqual(textlayout.clean_borders(None), [])

    def test_dashed_more_borders(self):
        solid = render(stroke_on=False, borders=[{"width": 6.0, "color": [1.0, 0.0, 0.0, 1.0]}])
        dashed = render(stroke_on=False, borders=[{"width": 6.0, "color": [1.0, 0.0, 0.0, 1.0], "dash": "dash"}])
        self.assertLess(count(dashed, (255, 0, 0)), count(solid, (255, 0, 0)))
        self.assertGreater(count(dashed, (255, 0, 0)), 50)


class FillAlpha(unittest.TestCase):
    def test_the_fill_can_be_see_through(self):
        solid = render(stroke_on=False)
        half = render(stroke_on=False, color=[1.0, 0.8, 0.2, 0.5])
        self.assertEqual(int(solid[..., 3].max()), 255)
        self.assertAlmostEqual(int(half[..., 3].max()), 128, delta=2)
        self.assertTrue(((solid[..., 3] > 250).sum()) > 0)
        self.assertEqual(tuple(half[half[..., 3] > 120][0][:3]), (255, 204, 51))      # (the colour is the same, only the A less)

    def test_a_colour_of_three_numbers_is_opaque(self):
        self.assertTrue((render(stroke_on=False, color=[1.0, 0.8, 0.2]) == render(stroke_on=False, color=[1.0, 0.8, 0.2, 1.0])).all())

    def test_a_border_shows_through_a_see_through_fill(self):
        a = render(stroke_align="center", stroke_below=True, color=[1.0, 0.8, 0.2, 0.3])
        self.assertGreater(count(a, (0, 0, 255), tol=140), 50)

    def test_the_borders_own_a(self):
        a = render(stroke_color=[0.0, 0.0, 1.0, 0.5])
        self.assertLess(int(a[..., 3][(np.abs(a[..., :3] - (0, 0, 255)).max(axis=2) < 5) & (a[..., 3] > 0)].max()), 140)


class InEdit(unittest.TestCase):
    def test_the_list_is_stored_clean_and_undone(self):
        p = proj()
        edit.add_text(p, 0, "字", 1_000_000)
        c = next(c for t in p["tracks"] for c in t["clips"] if c["type"] == "text")
        edit.set_param(p, c["id"], "text", "borders", [{"width": 5, "color": [1, 0, 0], "bogus": 1}])
        [b] = edit.find(p, c["id"])[1]["text"]["borders"]
        self.assertEqual((b["width"], b["color"], "bogus" in b), (5.0, [1.0, 0.0, 0.0, 1.0], False))
        edit.set_param(p, c["id"], "text", "stroke_join", "miter")
        self.assertEqual(edit.find(p, c["id"])[1]["text"]["stroke_join"], "miter")
        with self.assertRaises(edit.EditError):
            edit.set_param(p, c["id"], "text", "stroke_join", "sharp")

    def test_a_keyframed_colour_keeps_its_a(self):
        p = proj()
        edit.add_text(p, 0, "字", 1_000_000)
        c = next(c for t in p["tracks"] for c in t["clips"] if c["type"] == "text")
        cid = c["id"]
        edit.set_param(p, cid, "text", "color", [1.0, 0.0, 0.0])
        h = edit.find(p, cid)[1]["text"]
        h["color"] = {"keys": [[0, [1.0, 0.0, 0.0], 0, 0, 0, 0], [500_000, [0.0, 1.0, 0.0], 0, 0, 0, 0]]}
        edit.set_param(p, cid, "text", "color", [0.0, 0.0, 1.0, 0.5], 500_000)
        keys = edit.find(p, cid)[1]["text"]["color"]["keys"]
        self.assertEqual([len(k[1]) for k in keys], [4, 4])
        self.assertEqual(keys[0][1][3], 1.0)

    def test_a_text_style_takes_them_along(self):
        tx = {"borders": [{"width": 3.0}], "stroke_join": "bevel", "stroke_feather": 2.0}
        got = userlib.style_from_clip({"text": dict(tx)})["text"]
        self.assertEqual((got["stroke_join"], got["stroke_feather"], len(got["borders"])), ("bevel", 2.0, 1))


class Inspector(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.inspector import Inspector as Panel
        self.p = proj()
        edit.add_text(self.p, 0, "字", 1_000_000)
        self.id = next(c for t in self.p["tracks"] for c in t["clips"] if c["type"] == "text")["id"]
        self.ins = Panel()
        self.got = []
        self.ins.paramEdited.connect(lambda ids, g, k, v: self.got.append((g, k, v)))
        self.show()

    def show(self):
        self.ins.show_clips([edit.find(self.p, self.id)[1]], 0, 30)
        APP.processEvents()

    def blocks(self):
        return self.ins.borders_list.count()

    def test_add_edit_move_and_remove(self):
        w = self.ins.widgets
        self.assertEqual(self.blocks(), 0)
        w["borders_add"].click()
        self.assertEqual(self.got[-1][:2], ("text", "borders"))
        self.assertEqual(len(self.got[-1][2]), 1)
        edit.set_param(self.p, self.id, "text", "borders", self.got[-1][2])
        self.show()
        self.assertEqual(self.blocks(), 1)
        self.ins._border_set(0, "width", 7.0)
        self.assertEqual(self.got[-1][2][0]["width"], 7.0)
        edit.set_param(self.p, self.id, "text", "borders", self.got[-1][2])
        self.show()
        self.ins._border_add()
        edit.set_param(self.p, self.id, "text", "borders", self.got[-1][2])
        self.show()
        self.assertEqual(self.blocks(), 2)
        self.assertEqual(self.got[-1][2][1]["width"], 9.0)                # (a new one a little wider than the last)
        self.ins._border_move(0, 1)
        self.assertEqual([b["width"] for b in self.got[-1][2]], [9.0, 7.0])
        self.ins._border_move(1, 0)
        self.assertEqual([b["width"] for b in self.got[-1][2]], [7.0])

    def test_the_first_borders_new_fields_and_the_fill_alpha(self):
        w = self.ins.widgets
        self.assertIn("stroke_join", w)
        self.assertIn(("text", "stroke_feather"), w)
        edit.set_param(self.p, self.id, "text", "color", [1.0, 0.0, 0.0, 0.5])
        edit.set_param(self.p, self.id, "text", "stroke_join", "miter")
        self.show()
        self.assertEqual(w["color"].text(), "#ff000080")
        self.assertEqual(w["stroke_join"].currentData(), "miter")

    def test_texts_that_differ_show_a_note_and_cannot_add(self):
        edit.add_text(self.p, 0, "二", 1_000_000)
        other = [c for t in self.p["tracks"] for c in t["clips"] if c["type"] == "text" and c["id"] != self.id][0]
        edit.set_param(self.p, other["id"], "text", "borders", [{"width": 3}])
        self.ins.show_clips([edit.find(self.p, self.id)[1], edit.find(self.p, other["id"])[1]], 0, 30)
        APP.processEvents()
        self.assertFalse(self.ins.widgets["borders_add"].isEnabled())


if __name__ == "__main__":
    unittest.main()
