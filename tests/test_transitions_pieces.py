"""用形狀切開 (edit.cut_by_shapes): a clip cut into one piece per shape - copies of it, each cut by its shape; in a transition
the copies of a placeholder are that placeholder still, and show the real clip where the transition is used."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import assets, edit, glrender, project, render, transitions  # noqa: E402
from test_transitions_render import BLUE, FPS, H, RED, W, pixels, solid  # noqa: E402
S = 1_000_000


def left_half(cid, w, h):
    """A rectangle over the left half of a w x h canvas."""
    a = dict(assets.make(assets.get("shape.rect"), "#ffffff", "#000000", w, h), w=w / 2, h=h)
    return {"id": cid, "type": "image", "name": "左", "start_us": 0, "duration_us": transitions.UNIT_US, "source_start_us": 0,
            "media": {"path": "", "width": w, "height": h}, "asset": a,
            "transform": {"x": -0.5, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}


class CutByShapes(unittest.TestCase):
    def setUp(self):
        self.p = project.new(W, H, FPS)
        self.p["tracks"] = [{"id": "t0", "kind": "video", "name": "v",
                             "clips": [solid("a", 0, 2 * S, RED), solid("b", 2 * S, 2 * S, BLUE)]}]
        project.refresh_duration(self.p)
        project.link(self.p)
        self.h = edit.History(self.p)
        self.kid = self.h.do("新增轉場", edit.new_transition)
        self.comp = self.p["compounds"][self.kid]

    def test_a_placeholder_cut_by_a_shape_shows_its_clip_only_there(self):
        comp = self.comp
        sl = transitions.slots(comp)
        sl["b"]["transform"]["opacity"] = 0.0                       # (B hidden: A alone, to look at)
        comp["tracks"].append({"id": "txs", "kind": "video", "name": "形狀", "clips": [left_half("shape", comp["width"], comp["height"])]})
        pieces = self.h.do("用形狀切開", lambda _p: edit.cut_by_shapes(comp, sl["a"]["id"], ["shape"], (comp["width"], comp["height"])))
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0][transitions.SLOT], "a")
        self.assertNotEqual(pieces[0]["id"], sl["a"]["id"])
        self.assertTrue(edit.find(comp, "shape")[1].get("matte_only"))
        for t in comp["tracks"]:                                  # (the whole A gone: the piece alone)
            t["clips"] = [c for c in t["clips"] if c["id"] != sl["a"]["id"]]
        self.h.do("轉場", edit.add_transition, "b", self.kid, S, "center")
        for r in (render.Renderer(None), glrender.GLRenderer(None)):
            px = pixels(r.render(self.p, 20, W, H))
            self.assertGreater(px[H // 2, W // 4][0], 180, type(r).__name__)      # left: the red clip, through the piece
            self.assertLess(px[H // 2, 3 * W // 4][0], 60, type(r).__name__)      # right: nothing

    def test_it_needs_a_shape(self):
        sl = transitions.slots(self.comp)
        with self.assertRaises(edit.EditError):
            self.h.do("用形狀切開", lambda _p: edit.cut_by_shapes(self.comp, sl["a"]["id"], [sl["b"]["id"]], (1920, 1080)))


if __name__ == "__main__":
    unittest.main()
