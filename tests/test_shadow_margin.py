"""The preview draws more than the canvas (顯示畫布外: margin) or, zoomed in, a part of it (region): a 陰影 is as big then as in the export,
and particles as big and in the same places, on the canvas and inside groups and compounds drawn live - its lengths go by the frame, not by the picture that is drawn."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, glrender, project, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_svg_out import H, SEC, W, shape  # noqa: E402

APP = QApplication.instance() or QApplication([])


def shaded(c, **kw):
    c["transform"].update(dict(dict(shadow_on=True, shadow_x=30, shadow_y=30, shadow_blur=4, shadow_opacity=1.0), **kw))
    return c


class Margin(unittest.TestCase):
    def same(self, r, p, frame=0):
        """The canvas out of a picture with a margin, and a part of it, are the canvas drawn alone."""
        view = project.link(json.loads(project.dumps(project.link(p))))
        px = lambda **kw: render.image_to_array(r.render(view, frame, W, H, alpha=True, **kw)).astype(int)           # noqa: E731
        whole = px()
        wide = px(margin=.5)[H // 2:H // 2 + H, W // 2:W // 2 + W]
        part = px(region=(.25, .25, .75, .75))
        self.assertEqual(r.errors, [])
        for got, want in ((wide, whole), (part, whole[H // 4:H // 4 + H // 2, W // 4:W // 4 + W // 2])):
            self.assertLess((abs(got - want).max(axis=2) > 40).mean(), 0.002)
        return whole

    def scenes(self):
        p = project.new(W, H, 30)
        shaded(shape(p))
        yield "alone", p
        for how in ("group", "still", "live"):
            for scale, rotation in ((.5, 0), (1.6, 0), (.7, 30)):
                p = project.new(W, H, 30)
                ids = [shaded(shape(p, w=160, h=90))["id"], shape(p, "shape.star", x=.4, w=60, h=60)["id"]]
                g = edit.make_group(p, p, ids) if how == "group" else edit.make_compound(p, p, ids, 0, how == "still")
                if how == "live":
                    g["compound"]["duration_us"] = SEC
                # (about the canvas's middle, as a compound: where it lands between the px decides how many the two ways differ by)
                g["transform"].update(scale=scale, rotation=rotation, x=.2, pivot_x=0.0, pivot_y=0.0)
                yield f"{how} {scale}", p
                yield f"{how} {scale}, with one of its own", (shaded(g, shadow_x=-20), p)[1]

    def test_as_the_export_draws_it(self):
        r = render.Renderer()
        for name, p in self.scenes():
            with self.subTest(name):
                self.same(r, p)

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_on_the_gpu(self):
        r = glrender.make()
        for name, p in self.scenes():
            with self.subTest(name):
                self.same(r, p)

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_particles_too(self):
        r = glrender.make()
        for key in ("sparks", "shells", "magic", "pictures"):                # (from a point, bouncing, blown about, spread out)
            with self.subTest(key):
                p = project.new(W, H, 30)
                c = shape(p)
                c["asset"] = assets.normalize(dict(assets.make(assets.get("particle." + key), "#ffffff", "#000000", W, H), pt_count=60))
                c["duration_us"] = 5 * SEC
                self.assertGreater(self.same(r, p, 45)[..., :3].max(), 100)


if __name__ == "__main__":
    unittest.main()
