"""陰影: every picture clip has one in its 畫面 (transform shadow_*): the inspector shows and edits it, edit.set_param stores it, and
project.visual_effects(c, True) gives the effect that draws it (the renderers' own test is in test_glrender)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Shadow(unittest.TestCase):
    def test_the_effect_is_there_only_when_it_is_on(self):
        p = proj()
        c = edit.find(p, "c1")[1]
        self.assertEqual(project.visual_effects(c, True), [])
        edit.set_param(p, "c1", "transform", "shadow_on", True)
        edit.set_param(p, "c1", "transform", "shadow_x", 12)
        [e] = project.visual_effects(c, True)
        self.assertEqual((e["filter"], e["params"]["x"], e["params"]["on"]), (project.SHADOW, 12.0, True))
        self.assertEqual(project.visual_effects(c), [])                  # (a filter clip or 套用至背景 works on the effects without it)

    def test_the_inspector_shows_and_edits_it(self):
        from kiasecut.ui.inspector import Inspector
        p = proj()
        c = edit.find(p, "c1")[1]
        ins = Inspector()
        got = []
        ins.paramEdited.connect(lambda ids, g, k, v: got.append((g, k, v)))
        ins.show_clips([c], 0, 30)
        self.assertFalse(ins.widgets["clip_shadow_on"].isChecked())
        self.assertEqual(ins.widgets[("transform", "shadow_blur")].value(), 8.0)
        ins.widgets["clip_shadow_on"].click()
        self.assertEqual(got[-1], ("transform", "shadow_on", True))
        edit.set_param(p, "c1", "transform", "shadow_on", True)
        edit.set_param(p, "c1", "transform", "shadow_color", [1.0, 0.0, 0.0])
        ins.show_clips([c], 0, 30)
        self.assertTrue(ins.widgets["clip_shadow_on"].isChecked())
        self.assertEqual(ins.widgets["clip_shadow_color"].text(), "#ff0000")

    def test_a_texts_shadow_and_the_clips_shadow_have_fields_of_their_own(self):
        from kiasecut.ui.inspector import Inspector
        p = proj()
        edit.add_text(p, 0, "字", 1_000_000)
        c = next(c for t in p["tracks"] for c in t["clips"] if c["type"] == "text")
        edit.set_param(p, c["id"], "text", "shadow_color", [0.0, 1.0, 0.0, 1.0])
        edit.set_param(p, c["id"], "text", "shadow_on", True)
        edit.set_param(p, c["id"], "transform", "shadow_color", [1.0, 0.0, 0.0])
        edit.set_param(p, c["id"], "transform", "shadow_on", True)
        ins = Inspector()
        ins.show_clips([edit.find(p, c["id"])[1]], 0, 30)
        w = ins.widgets
        self.assertEqual((w["shadow_color"].text(), w["clip_shadow_color"].text()), ("#00ff00", "#ff0000"))      # (both on: both shown)
        self.assertEqual((w["shadow_on"].isChecked(), w["clip_shadow_on"].isChecked()), (True, True))
        self.assertEqual(w["shadow_kind"].currentIndex(), -1)


class Kinds(unittest.TestCase):
    """One 陰影 for a text: of the words, or of the whole clip; the one becomes the other as it looks."""

    def setUp(self):
        import test_driven_numbers as driven
        self.d = driven
        self.p = project.new(1920, 1080, 30)
        self.p["tracks"][:] = []
        back = driven.shape(self.p, "bg", w=1920, h=1080)
        back["asset"]["color"] = [1.0, 1.0, 1.0, 1.0]
        self.t = edit.add_text(self.p, 0, "Ab", duration_us=4_000_000)
        self.t["text"].update(size=30.0, color=[0.2, 0.4, 1.0])
        project.refresh_duration(self.p)

    def pictures(self, frame=0):
        from kiasecut import render
        import copy
        out = []
        for ren in (render.Renderer(), self.d.gl_renderer()):
            if ren is not None:
                out.append(self.d.pixels(ren.render(copy.deepcopy(self.p), frame, 960, 540)))
        return out

    def near(self, a, b, tol=9):
        import numpy as np
        for x, y in zip(a, b):
            d = np.abs(x - y)
            self.assertLess(np.percentile(d, 99.9), tol)                     # (an edge pixel here and there aside)
            self.assertLess(d.mean(), 0.35)

    def test_which_it_has(self):
        kind = lambda: project.shadow_kind(self.t)
        self.assertEqual(kind(), "text")
        self.t["transform"]["shadow_x"] = 3.0
        self.assertEqual(kind(), "clip")                                     # (off, but the one set last)
        self.t["text"]["shadow_on"] = True
        self.assertEqual(kind(), "text")
        self.t["transform"]["shadow_on"] = {"keys": [[0, False, 0, 0, 0, 0]]}
        self.assertEqual(kind(), "both")

    def test_it_looks_the_same_either_way(self):
        import numpy as np
        for turned, scale, blur in ((0.0, 1.0, 0.0), (0.0, 1.0, 12.0), (35.0, 1.6, 8.0), (-120.0, 0.7, 5.0)):
            self.t["transform"].update(rotation=turned, scale=scale)
            for k in edit.SHADOW_FIELDS:
                self.t["text"].pop(k, None)
                self.t["transform"].pop(k, None)
            plain = self.pictures()
            # (whole pixels at the half size drawn here: between two, the two smooth a sharp edge a little differently)
            self.t["text"].update(shadow_on=True, shadow_color=[0.8, 0.1, 0.0, 0.6], shadow_x=40.0, shadow_y=-24.0, shadow_blur=blur)
            words = self.pictures()
            self.assertGreater(np.abs(words[0] - plain[0]).mean(), 0.2)
            edit.set_shadow_kind(self.p, self.t["id"], "clip")
            self.assertEqual(project.shadow_kind(self.t), "clip")
            self.assertFalse(any(k.startswith("shadow_") for k in self.t["text"]))
            self.near(words, self.pictures())
            edit.set_shadow_kind(self.p, self.t["id"], "text")
            got = self.t["text"]
            self.assertAlmostEqual(got["shadow_x"], 40.0, places=2)
            self.assertAlmostEqual(got["shadow_y"], -24.0, places=2)
            self.assertAlmostEqual(got["shadow_blur"], blur, places=2)
            self.assertEqual([round(v, 4) for v in got["shadow_color"]], [0.8, 0.1, 0.0, 0.6])

    def test_keyframes_go_along(self):
        from kiasecut import curves
        self.t["text"].update(shadow_on={"keys": [[0, False, 0, 0, 0, 0], [500_000, True, 0, 0, 0, 0]]}, shadow_y=10.0,
                              shadow_x={"keys": [[0, 0.0, 0, 0, 300_000, 0.0], [1_000_000, 60.0, -300_000, 0.0, 0, 0]]},
                              shadow_color={"keys": [[0, [0.0, 0.0, 0.0, 1.0], 0, 0, 0, 0], [1_000_000, [1.0, 0.0, 0.0, 0.5], 0, 0, 0, 0]]})
        self.t["transform"]["scale"] = 2.0
        want = self.pictures(20)
        edit.set_shadow_kind(self.p, self.t["id"], "clip")
        tf = self.t["transform"]
        self.assertEqual([k[1] for k in tf["shadow_x"]["keys"]], [0.0, 120.0])
        self.assertEqual(tf["shadow_x"]["keys"][0][4], 300_000)               # (their easing too)
        self.assertAlmostEqual(curves.value(tf["shadow_opacity"], 500_000), 0.75)
        self.assertEqual(tf["shadow_y"], 20.0)
        self.assertEqual(len(tf["shadow_on"]["keys"]), 2)
        self.near(want, self.pictures(20))

    def test_both_and_bound_ones(self):
        self.t["text"]["shadow_on"] = self.t["transform"]["shadow_on"] = True
        self.t["transform"]["shadow_x"] = 9.0
        edit.set_shadow_kind(self.p, self.t["id"], "text")                    # (the other is switched off, nothing is mixed)
        self.assertEqual((project.shadow_kind(self.t), self.t["transform"]["shadow_x"]), ("text", 9.0))
        edit.set_prop_expr(self.p, self.t["id"], "text.shadow_x", "5")
        with self.assertRaises(edit.EditError):
            edit.set_shadow_kind(self.p, self.t["id"], "clip")

    def test_the_panel(self):
        from kiasecut.ui.inspector import Inspector
        ins = Inspector()
        got = []
        ins.shadowKindChosen.connect(lambda ids, k: got.append((ids, k)))
        ins.show_clips([self.t], 0, 30)
        w = ins.widgets
        self.assertEqual(w["shadow_kind"].currentData(), "text")
        self.assertIn("shadow_on", w)
        self.assertNotIn("clip_shadow_on", w)
        w["shadow_kind"].activated.emit(1)
        self.assertEqual(got, [([self.t["id"]], "clip")])
        self.t["text"]["shadow_on"] = True
        edit.set_shadow_kind(self.p, self.t["id"], "clip")
        ins.show_clips([self.t], 0, 30)
        w = ins.widgets
        self.assertEqual((w["shadow_kind"].currentData(), "shadow_on" in w, w["clip_shadow_on"].isChecked()), ("clip", False, True))
        self.assertIn(("transform", "shadow_spread"), w)


if __name__ == "__main__":
    unittest.main()
