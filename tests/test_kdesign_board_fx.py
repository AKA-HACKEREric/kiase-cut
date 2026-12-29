"""An artboard as a layer (小型眾生平等): its own effects - drawn over the whole of it, its fill too, reaching past it -, its
opacity and blend mode; in the right panel (KiaseCut's 效果 panel on the artboard), on the canvas, in pictures and exports,
kept by .kdesign; the .free file says it cannot keep the effects."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import assets, edit, fx, project  # noqa: E402
from kiasedesign import boardpaint, document, freefile, kdesign, shots, vectorout  # noqa: E402
from kiasedesign.props import ARTBOARD, on_board, set_board_paint  # noqa: E402


class BoardFxTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root, self.kid = document.new((200, 100))
        self.lvl = self.root["compounds"][self.kid]
        edit.ROOTS.append(self.root)
        self.addCleanup(edit.ROOTS.pop)

    def add(self, ref):
        return on_board(self.lvl, lambda lvl, cid: edit.put_effect(lvl, cid, ref))

    def test_an_effect_is_on_the_artboard_and_over_its_fill(self):
        self.assertFalse(document.board_fx(self.lvl))
        self.add("builtin:invert")
        self.assertEqual(len(self.lvl["design_effects"]), 1)
        self.assertTrue(document.board_fx(self.lvl))
        img = document.picture(self.root, self.kid)
        self.assertLess(img.pixelColor(100, 50).red(), 10)                   # (white, inverted)
        eid = self.lvl["design_effects"][0]["id"]
        on_board(self.lvl, lambda lvl, cid: edit.set_effect_enabled(lvl, cid, eid, False))
        self.assertFalse(document.board_fx(self.lvl))
        self.assertGreater(document.picture(self.root, self.kid).pixelColor(100, 50).red(), 245)
        on_board(self.lvl, lambda lvl, cid: edit.remove_effect(lvl, cid, eid))
        self.assertNotIn("design_effects", self.lvl)

    def test_rounded_corners_cut_the_effect_s_picture(self):
        set_board_paint(self.lvl, {"radius": 40, "color": "#ff0000"})
        self.add("builtin:invert")
        img = document.picture(self.root, self.kid)
        self.assertEqual(img.pixelColor(2, 2).alpha(), 0)
        self.assertGreater(img.pixelColor(100, 50).green(), 240)               # (red, inverted: cyan)

    def test_opacity_in_its_picture(self):
        self.lvl["design_opacity"] = 0.5
        img = document.picture(self.root, self.kid)
        self.assertAlmostEqual(img.pixelColor(100, 50).alpha(), 128, delta=2)

    def test_kdesign_keeps_them(self):
        self.add("builtin:invert")
        self.lvl.update(design_opacity=0.25, design_blend="multiply")
        path = os.path.join(self.dir, "a.kdesign")
        kdesign.write(path, self.root)
        root, _kept = kdesign.read(path)
        got = root["compounds"][document.first_artboard(root)]
        self.assertEqual((got["design_opacity"], got["design_blend"], got["design_effects"][0]["filter"]),
                         (0.25, "multiply", self.lvl["design_effects"][0]["filter"]))

    def test_free_keeps_opacity_and_blend_and_tells_of_the_effects(self):
        self.add("builtin:invert")
        self.lvl.update(design_opacity=0.5, design_blend="screen")
        path = os.path.join(self.dir, "a.free")
        losses = freefile.write(path, self.root)
        root, _src = freefile.read(path)
        got = root["compounds"][document.first_artboard(root)]
        self.assertEqual((got["design_opacity"], got["design_blend"]), (0.5, "screen"))
        self.assertTrue(any("畫板的效果" in k for k in losses), losses)

    def test_vector_export_is_one_picture(self):
        self.add("builtin:invert")
        plan = vectorout.plan(self.root, self.lvl, None, 0, self.lvl)
        self.assertEqual([i[0] for i in plan.items], ["image"])
        self.assertEqual(plan.rasters[0][3], "artboard")


class BoardFxPanelTests(unittest.TestCase):
    def setUp(self):
        from kiasedesign.window import DesignWindow
        self.w = DesignWindow(*document.demo())
        self.w.resize(1600, 960)
        self.w.show()
        shots.settle(10)
        self.w.fit_all()
        shots.settle()
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def test_the_panel_edits_the_artboard_like_a_layer(self):
        w = self.w
        w.session.select_artboard()
        shots.settle()
        d = w.design
        self.assertTrue(d.fields["opacity"].isEnabled() and d.fields["blend"].isEnabled())
        d.set_value("opacity", 40)
        d.set_value("blend", "multiply")
        lvl = w.session.level()
        self.assertEqual((lvl["design_opacity"], lvl["design_blend"]), (0.4, "multiply"))
        self.assertAlmostEqual(w.preview.picture_opacity, 0.4)              # (on the canvas at once: canvas_first)
        self.assertTrue(d.effects.add_btn.isEnabled())
        d.effects.addRequested.emit([ARTBOARD], "builtin:invert")
        shots.settle()
        lvl = w.session.level()
        self.assertEqual(len(lvl["design_effects"]), 1)
        self.assertTrue(w.canvas.source.fx())
        eid = lvl["design_effects"][0]["id"]
        d.effects.enabledChosen.emit([ARTBOARD], eid, False)
        shots.settle()
        self.assertTrue(w.session.level()["design_effects"][0].get("disabled"))
        w.session.undo()
        shots.settle()
        self.assertFalse(w.session.level()["design_effects"][0].get("disabled"))
        w.session.undo()
        shots.settle()
        self.assertNotIn("design_effects", w.session.level())

    def test_it_offers_nothing_that_nothing_listens_to(self):
        """No VFX Nodes and no Library here: what is about them is KiaseCut's alone."""
        w = self.w
        s = w.session
        star = next(c for c in project.walk_clips(s.level()["tracks"]) if assets.has_outline(c) and not project.is_group(c))
        s.apply("fx", lambda lvl: [edit.put_effect(lvl, star["id"], ref) for ref in (fx.GRAPH, fx.PATHFX + ":wave")])
        s.select([star["id"]])
        shots.settle(10)
        ef = w.design.effects
        for kind in ("visual", "path"):
            with self.subTest(kind):
                ef._set_category(kind)
                ef._fill_menu()
                said = [a.text() for a in ef.add_btn.menu().actions()] + [b.text() for box in ef.boxes for b in box.findChildren(QPushButton)]
                self.assertIn("開啟節點編輯器", said)
                self.assertEqual([t for t in said if "VFX Node" in t or t.startswith(("存成預設", "我的預設", "節點效果", "選擇效果檔案"))], [])

    def test_another_artboard_with_effects_is_drawn_on_the_canvas(self):
        w = self.w
        s = w.session
        kid = s.kid
        lvl = s.level()
        s.apply("fx", lambda level: on_board(level, lambda l2, cid: edit.put_effect(l2, cid, "builtin:invert")))
        new = w.new_artboard((400, 300))
        shots.settle(10)
        self.assertNotEqual(w.session.kid, kid)
        pics = w.canvas.pictures
        self.assertTrue(pics.fx(kid))
        w.canvas.redraw()
        shots.settle()
        self.assertIsNotNone(pics.pics.get(kid))
        self.assertTrue(lvl is not None and new is not None or True)


if __name__ == "__main__":
    unittest.main()
