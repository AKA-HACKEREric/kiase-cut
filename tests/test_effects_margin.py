"""The preview draws more than the canvas (顯示畫布外: margin) or a part of it (region): every built-in effect does on the canvas what it does
in the export - its waves, dots, splits and lengths go by the canvas (Renderer.framed), not by the picture that is drawn."""
import glob
import json
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, glrender, nodegraph, project, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_svg_out import H, SEC, W, shape  # noqa: E402

APP = QApplication.instance() or QApplication([])
NAMES = sorted(n for n in (os.path.basename(f)[:-5] for f in glob.glob(os.path.join(ROOT, "kiasecut", "filters", "*.glsl"))) if n[0] != "_")
FRAME = 3


def scene():
    """(a project of a turned shape and a small star over it, the shape's clip)."""
    p = project.new(W, H, 30)
    c = shape(p, w=220, h=120, fill_type="gradient", fill_stops=[[0, [1, .2, 0, 1]], [1, [0, .2, 1, 1]]])
    c["transform"].update(x=.1, rotation=20)
    shape(p, "shape.star", w=70, h=70, color="#ffffff")
    return p, c


def effect(name, rnd=None):
    """A new effect; rnd: some of its numbers and switches moved off what they start at."""
    e = fx.new_effect("builtin:" + name, "e1")
    if "seed" in e["params"]:
        e["params"]["seed"] = 7
    for q in fx.get("builtin:" + name).params if rnd else ():
        if q.name != "seed" and rnd.random() < .5:
            if q.type == "bool":
                e["params"][q.name] = rnd.random() < .5
            elif q.type == "float":
                e["params"][q.name] = q.default + (rnd.uniform(q.lo, q.hi) - q.default) * .3
    return e


@unittest.skipUnless(HAVE_GL, "no OpenGL")
class EffectsMargin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gpu = glrender.make()

    def apart(self, r, p):
        """How far (0 - 255, on average) the canvas is from itself drawn with a margin, and as a part."""
        view = project.link(json.loads(project.dumps(project.link(p))))
        px = lambda **kw: render.image_to_array(r.render(view, FRAME, W, H, alpha=True, **kw)).astype(int)       # noqa: E731
        whole = px()
        wide = px(margin=.5)[H // 2:H // 2 + H, W // 2:W // 2 + W]
        part = px(region=(.05, .05, .95, .95))
        r.errors.clear()
        return abs(whole - wide).mean(), abs(whole[18:18 + part.shape[0], 32:32 + part.shape[1]] - part).mean()

    def each(self, r, names, how, rnd=False):
        for name in names:
            p, c = scene()
            e = effect(name, random.Random(name) if rnd else None)
            if how == "clip":
                c["effects"] = [e]
            else:
                f = edit.add_filter_clip(p, "builtin:" + name, 0)
                f["effects"], f["duration_us"] = [e], SEC
            with self.subTest(name, how=how):
                margin, part = self.apart(r, p)
                self.assertLess(margin, 0.6)
                self.assertLess(part, 1.5)                          # (its edges fall between two px of the whole: noise shows it)

    def test_every_effect_on_a_clip(self):
        self.each(self.gpu, NAMES, "clip")

    def test_every_effect_on_an_effect_clip(self):
        self.each(self.gpu, NAMES, "filter", rnd=True)

    def test_the_cpu_renderer(self):
        self.each(render.Renderer(), ("halftone", "wave", "pixelate", "split_screen", "blender_lens_distortion", "blur_number"), "clip", rnd=True)

    def test_node_effects(self):
        """Also panned: a node's kept picture is not used for another part of the canvas."""
        for refs in (("nodes/tex_noise",), ("nodes/tex_noise", "nodes/rotate"), ("halftone",), ("blender_lens_distortion",)):
            p, c = scene()
            g = (e := edit.add_effect(p, c["id"], fx.GRAPH))["graph"]
            ids = ["input"] + [nodegraph.add_node(g, {"type": "filter", "ref": "builtin:" + r}) for r in refs] + ["output"]
            g["links"] = [{"from": a, "to": b, "socket": "src"} for a, b in zip(ids, ids[1:])]
            for k, v in nodegraph.default_params(g).items():
                e["params"].setdefault(k, v)
            view = project.link(json.loads(project.dumps(project.link(p))))
            px = lambda **kw: render.image_to_array(self.gpu.render(view, FRAME, W, H, alpha=True, **kw)).astype(int)       # noqa: E731
            with self.subTest(refs):
                whole = px()
                self.assertGreater(whole.max(), 100)
                self.assertLess(abs(whole - px(margin=.5)[H // 2:H // 2 + H, W // 2:W // 2 + W]).mean(), 0.6)
                for x in (32, 64):
                    part = px(region=(x / W, .05, x / W + .8, .85))
                    got = whole[18:18 + part.shape[0], x:x + part.shape[1]]
                    self.assertLess(abs(got - part)[40:-40, 60:-60].mean(), 1.0)
                self.assertEqual(self.gpu.errors, [])

    def test_which_filters_mind_their_place(self):
        d = lambda code: fx.parse("// @filter x\nvec4 effect(vec2 uv) { return %s; }" % code, "x")                          # noqa: E731
        self.assertFalse(fx.by_place(d("src(uv)")))
        self.assertTrue(fx.by_place(d("vec4(gl_FragCoord.x)")))
        self.assertTrue(fx.by_place(d("texelFetch(source, ivec2(0), 0)")))
        self.assertEqual([n for n in NAMES if fx.by_place(fx.get("builtin:" + n))], [])


if __name__ == "__main__":
    unittest.main()
