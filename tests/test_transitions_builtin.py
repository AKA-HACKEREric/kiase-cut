"""The built-in transitions (交叉淡化, 黑場, 白場): ordinary transition compounds put into the project the first time one is
used and shared by every junction that uses it; what each draws, on both renderers; and the Library's 轉場 tab."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])      # (before test_transitions_render makes an application without widgets)

from kiasecut import components, edit, glrender, project, render, transitions  # noqa: E402
from test_transitions_render import BLUE, FPS, H, HAVE_GL, RED, S, W, mix, pixels, solid  # noqa: E402

KEY = transitions.KEY


def proj(ref="builtin:fade", length=S):
    p = project.new(W, H, FPS)
    p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": [solid("a", 0, 2 * S, RED), solid("b", 2 * S, 2 * S, BLUE),
                                                                         solid("c", 4 * S, 2 * S, RED)]}]
    project.refresh_duration(p)
    project.link(p)
    h = edit.History(p)
    if ref:
        h.do("轉場", edit.add_transition, "b", ref, length)
    return p, h


class BuiltIns(unittest.TestCase):
    def test_each_is_a_transition_compound_with_both_placeholders(self):
        self.assertEqual(list(transitions.BUILTINS)[:3], ["fade", "black", "white"])
        self.assertTrue({"flash", "push_left", "slide_up", "wipe_right", "zoom", "spin", "blur", "glitch", "shatter"} <= set(transitions.BUILTINS))
        for key, (name, _make) in transitions.BUILTINS.items():
            comp = transitions.builtin(key, edit.new_clip_id)
            self.assertTrue(transitions.is_transition(comp), key)
            self.assertEqual((comp["name"], comp["builtin"], comp["duration_us"]), (name, key, transitions.UNIT_US))
            self.assertEqual(sorted(transitions.slots(comp)), ["a", "b"])
            ids = [c["id"] for t in comp["tracks"] for c in t["clips"]]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertTrue(components.is_component(comp))

    def test_one_is_put_into_the_project_when_first_used_and_shared_after(self):
        p, h = proj(None)
        self.assertFalse(any(transitions.is_transition(c) for c in p["compounds"].values()))
        h.do("轉場", edit.add_transition, "b", "builtin:fade")
        h.do("轉場", edit.add_transition, "c", "builtin:fade")
        made = [k for k, c in p["compounds"].items() if transitions.is_transition(c)]
        self.assertEqual(made, ["tx_fade"])
        self.assertEqual((edit.find(p, "b")[1][KEY]["id"], edit.find(p, "c")[1][KEY]["id"]), ("tx_fade", "tx_fade"))
        self.assertIn("tx_fade", project.group_compounds(p))            # (not in the compound lists)
        h.undo()
        h.undo()
        self.assertNotIn("tx_fade", p["compounds"])                     # (it came with the edit, it goes with it)
        with self.assertRaises(edit.EditError):
            h.do("轉場", edit.add_transition, "b", "builtin:nothing")

    def test_a_built_in_in_use_can_be_changed_like_any_compound(self):
        """It is the project's own from then on: changing it changes every junction that uses it."""
        p, h = proj()
        h.do("改", lambda root: transitions.slots(root["compounds"]["tx_fade"])["b"].__setitem__("blend", "normal"))
        h.do("轉場", edit.add_transition, "c", "builtin:fade")
        self.assertEqual(transitions.slots(p["compounds"]["tx_fade"])["b"]["blend"], "normal")

    def test_the_colour_of_a_dip_is_its_parameter(self):
        for key, colour in (("black", [0.0, 0.0, 0.0, 1.0]), ("white", [1.0, 1.0, 1.0, 1.0])):
            comp = transitions.builtin(key, edit.new_clip_id)
            (p1,) = components.params(comp)
            self.assertEqual((p1["kind"], p1["name"]), ("color", "顏色"))
            self.assertEqual(components.default(comp, p1), colour)


class Drawn:
    def colour(self, p, n):
        px = pixels(self.r.render(p, n, W, H))
        self.assertEqual(self.r.errors, [])
        self.assertLessEqual(int(np.ptp(px.reshape(-1, 3), axis=0).max()), 1)
        return tuple(int(v) for v in px[H // 2, W // 2])

    def near(self, got, want, tol=2):
        self.assertTrue(all(abs(g - w) <= tol for g, w in zip(got, want)), f"{got} is not {tuple(round(w) for w in want)}")

    def test_cross_fade(self):
        p, _h = proj("builtin:fade")                           # 1.5 s - 2.5 s: frames 15 - 24
        self.near(self.colour(p, 14), RED, 0)
        self.near(self.colour(p, 15), RED)                     # 0 %
        self.near(self.colour(p, 20), mix(RED, BLUE, 0.5))     # 50 %
        self.near(self.colour(p, 24), mix(RED, BLUE, 0.9))
        self.near(self.colour(p, 25), BLUE, 0)                 # 100 %

    def test_dip_to_black_and_white(self):
        for ref, colour in (("builtin:black", (0, 0, 0)), ("builtin:white", (255, 255, 255))):
            p, _h = proj(ref, 2 * S)                           # 1 s - 3 s: frames 10 - 29
            self.near(self.colour(p, 9), RED, 0)
            self.near(self.colour(p, 10), RED)                 # 0 %: A
            self.near(self.colour(p, 15), mix(RED, colour, 0.5))     # 25 %: A half under the colour
            self.near(self.colour(p, 20), colour)              # 50 %: the colour alone
            self.near(self.colour(p, 25), mix(BLUE, colour, 0.5))    # 75 %: B half under it
            self.near(self.colour(p, 29), mix(BLUE, colour, 0.1))
            self.near(self.colour(p, 30), BLUE, 0)

    def test_the_dip_s_colour_can_be_set_at_the_junction(self):
        p, h = proj("builtin:black", 2 * S)
        h.do("轉場參數", edit.set_transition_param, "b", "p1", "#00ff00")
        self.near(self.colour(p, 20), (0, 255, 0))
        h.do("轉場", edit.add_transition, "c", "builtin:black", 2 * S)       # another junction keeps the transition's own
        self.near(self.colour(p, 40), (0, 0, 0))

    def test_the_sample_view_shows_the_transition_between_two_colours(self):
        a, b = (tuple(int(transitions.SLOT_COLORS[k][i:i + 2], 16) for i in (1, 3, 5)) for k in ("a", "b"))
        view = transitions.sample(transitions.builtin("fade", edit.new_clip_id), fps=10.0)
        self.near(self.colour(view, 0), a)
        self.near(self.colour(view, 5), mix(a, b, 0.5))
        self.near(self.colour(view, 9), mix(a, b, 0.9))


class CpuDrawn(Drawn, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = render.Renderer()


@unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
class GpuDrawn(Drawn, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = glrender.GLRenderer()


class LibraryTab(unittest.TestCase):
    def test_the_tab_lists_the_built_ins_with_pictures_and_drags_their_reference(self):
        from kiasecut.ui.timeline import TRANSITION_MIME
        from kiasecut.ui.transition_library import THUMB, TransitionLibrary
        lib = TransitionLibrary()
        items = [lib.list.item(i) for i in range(lib.list.count())]
        self.assertEqual([it.text() for it in items][:3], ["交叉淡化", "黑場", "白場"])
        self.assertEqual(len(items), len(transitions.BUILTINS))
        for it in items:
            pm = it.icon().pixmap(*THUMB)
            self.assertFalse(pm.isNull())
        pics = [it.icon().pixmap(*THUMB).toImage().pixelColor(THUMB[0] // 2, THUMB[1] // 2).getRgb()[:3] for it in items[:3]]
        self.assertEqual(len(set(pics)), 3)                      # (each its own picture)
        md = lib.list.mimeData([items[1]])
        self.assertEqual(bytes(md.data(TRANSITION_MIME)).decode(), "builtin:black")
        got = []
        lib.chosen.connect(got.append)
        lib.list.itemDoubleClicked.emit(items[0])
        self.assertEqual(got, ["builtin:fade"])

    def test_the_browsers_have_a_transitions_panel(self):
        from kiasecut.ui import docks
        self.assertIn("transitions", docks.LEFT)
        self.assertEqual(docks.TITLES["transitions"], "轉場")
        self.assertNotIn("transitions", docks.MAIN.optional)     # (a layout saved before it gets it in the browsers' tabs)


if __name__ == "__main__":
    unittest.main()
