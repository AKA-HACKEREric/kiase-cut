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


class FixedDrawn(unittest.TestCase):
    def test_a_fixed_section_is_drawn_at_its_own_pace(self):
        """A cross-fade whose first half is 固定長度, over a 2 s overlap: 0.3 s in it is 30 % through (not 15 %)."""
        from test_transitions_render import mix, proj
        p = proj([solid("a", 0, 3 * S, RED), solid("b", 3 * S, 3 * S, BLUE)], length=2 * S)      # overlap 2 - 4 s
        kid = edit.find(p, "b")[1][transitions.KEY]["id"]
        comp = p["compounds"][kid]
        edit.set_transition_fixed(comp, 0, transitions.UNIT_US // 2)
        for r in (render.Renderer(None), glrender.GLRenderer(None)):
            px = pixels(r.render(p, 23, W, H))[H // 2, W // 2]
            want = mix(RED, BLUE, 0.3)
            self.assertTrue(all(abs(int(g) - w) <= 3 for g, w in zip(px, want)), (type(r).__name__, px, want))


class SlotNodes(unittest.TestCase):
    def test_a_node_reads_the_outgoing_clip_through_transition_a(self):
        """轉場 ▸ A as a source node: a layer of the transition whose node effect shows A, with A and B themselves 只當遮罩 (not drawn, read) -
        where the transition is used it is the outgoing clip."""
        from kiasecut import fx, nodegraph as ng
        from test_transitions_render import proj
        p = proj([solid("a", 0, 2 * S, RED), solid("b", 2 * S, 2 * S, BLUE)], make=None)
        h = edit.History(p)
        kid = h.do("新增轉場", edit.new_transition)
        comp = p["compounds"][kid]
        for c in transitions.slots(comp).values():
            c["matte_only"] = True                            # (not drawn themselves: only read)
        top = solid("top", 0, transitions.UNIT_US, (0, 0, 0))
        comp["tracks"].append({"id": "txt", "kind": "video", "name": "top", "clips": [top]})
        e = edit.put_effect(comp, "top", fx.GRAPH)
        nid = edit.add_graph_node(comp, "top", e["id"], {"type": ng.SOURCE, "kind": "track", "slot": "a"})
        self.assertEqual(e["sources"][nid]["clip_id"], transitions.slots(comp)["a"]["id"])
        ng.connect(e["graph"], nid, "output", "src")
        h.do("轉場", edit.add_transition, "b", kid, S, "center")
        for r in (render.Renderer(None), glrender.GLRenderer(None)):
            px = pixels(r.render(p, 20, W, H))[H // 2, W // 2]
            self.assertTrue(px[0] > 180 and px[2] < 80, (type(r).__name__, px))
        with self.assertRaises(edit.EditError):              # (not in a transition: no A)
            edit.add_graph_node(p, "a", edit.put_effect(p, "a", fx.GRAPH)["id"], {"type": ng.SOURCE, "kind": "track", "slot": "a"})


class SlotPreview(unittest.TestCase):
    def test_a_picture_to_look_at_is_only_for_the_editor(self):
        import tempfile
        from PySide6.QtGui import QColor, QImage
        from test_transitions_render import GREEN, proj
        path = os.path.join(tempfile.mkdtemp(), "look.png")
        im = QImage(32, 18, QImage.Format_RGB32)
        im.fill(QColor(*GREEN))
        im.save(path)
        p = proj([solid("a", 0, 2 * S, RED), solid("b", 2 * S, 2 * S, BLUE)], make=None)
        h = edit.History(p)
        kid = h.do("新增轉場", edit.new_transition)
        comp = p["compounds"][kid]
        sl = transitions.slots(comp)
        sl["b"]["transform"]["opacity"] = 0.0
        h.do("預覽", lambda _p: edit.set_slot_preview(comp, sl["a"]["id"], {"kind": "image", "path": path, "width": 32, "height": 18}))
        a = transitions.slots(comp)["a"]
        self.assertEqual((a["type"], a["media"]["path"], a.get("asset")), ("image", path, None))
        h.do("轉場", edit.add_transition, "b", kid, S, "center")
        for r in (render.Renderer(None), glrender.GLRenderer(None)):
            px = pixels(r.render(p, 20, W, H))[H // 2, W // 2]
            self.assertTrue(px[0] > 180 and px[1] < 80, (type(r).__name__, px))        # the real clip, not the picture
        h.do("預覽", lambda _p: edit.set_slot_preview(comp, sl["a"]["id"], None))
        a = transitions.slots(comp)["a"]
        self.assertEqual((a["type"], a["asset"]["family"]), ("image", "solid"))
        with self.assertRaises(edit.EditError):
            edit.set_slot_preview(p, "a", None)


class OwnPictures(unittest.TestCase):
    def test_a_new_transition_shows_kiasecuts_a_and_b(self):
        """images/transition-a.png / -b.png: copied into the project's Media and shown on a new transition's A and B (and a
        built-in put into the project) while it is edited; a file gone is made again."""
        import shutil
        import tempfile
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        look = {w: assets.transition_item(media, w) for w in ("a", "b")}
        self.assertEqual((look["a"]["width"], look["a"]["height"]), (1280, 720))
        self.assertTrue(os.path.isfile(look["a"]["path"]) and look["a"]["path"] != look["b"]["path"])
        p = project.new(W, H, FPS)
        kid = edit.new_transition(p, None, look)
        sl = transitions.slots(p["compounds"][kid])
        self.assertEqual({w: (c["type"], c["media"]["path"], c.get("asset")) for w, c in sl.items()},
                         {w: ("image", look[w]["path"], None) for w in ("a", "b")})
        self.assertEqual(transitions.ensure(p, "builtin:push_left", edit.new_clip_id, look), "tx_push_left")
        self.assertEqual(transitions.slots(p["compounds"]["tx_push_left"])["b"]["media"]["path"], look["b"]["path"])
        view = dict(p, tracks=p["compounds"][kid]["tracks"], width=W, height=H)
        px = pixels(render.Renderer(None).render(view, 0, W, H))[H // 2, W // 4]
        self.assertTrue(px[1] > 80 and px[0] < 60, px)                  # (B's green, over A: the picture, not a plain colour)
        os.remove(look["a"]["path"])
        self.assertEqual(assets.redraw(look["a"]["path"], media), look["a"]["path"])
        self.assertTrue(os.path.isfile(look["a"]["path"]))


if __name__ == "__main__":
    unittest.main()
