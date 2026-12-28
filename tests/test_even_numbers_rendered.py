"""Numbers drawn as one pixel (nodegraph.single_pixels; tests/test_even_numbers.py) change no picture of a project, not by one value: in the
preview (with 畫布外, with the 預覽 node and the thumbnails), by the CPU renderer, in an export and in KiaseLive's helper."""
import contextlib
import copy
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fuse, fx, glrender, nodegraph as ng, project, render, renderexport  # noqa: E402
from kiaselive import show  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_even_numbers import before_a_broken_one, scene  # noqa: E402
from test_svg_out import H, W, shape  # noqa: E402

APP = QApplication.instance() or QApplication([])
FRAMES = (1, 7, 8, 22)                                   # (of a clip of a second)
SIZES = ((W, H), (W // 2, H // 2), (W * 3 // 2, H * 3 // 2))


def project_of(overscan):
    """(a project of a shape whose node effect has numbers in it, the names of the effect's nodes)."""
    p = project.new(W, H, 30)
    c = shape(p, w=220, h=120, fill_type="gradient", fill_stops=[[0, [1, .2, 0, 1]], [1, [0, .2, 1, 1]]])
    c["transform"].update(x=.1, rotation=20)
    e = edit.add_effect(p, c["id"], fx.GRAPH)
    e["graph"], values, ids = scene(m__value=47.3)
    e["params"].update(values)
    e["overscan"] = overscan
    return p, e, ids


def pixels(img):
    return render.image_to_array(img).copy()


@contextlib.contextmanager
def numbers_whole():
    was, fuse.numbers_once = fuse.numbers_once, False
    try:
        yield
    finally:
        fuse.numbers_once = was


class Rendered(unittest.TestCase):
    def setUp(self):
        self.sizes = []                                   # the sizes of the pictures the filters of node effects drew
        run = fx.Engine.run_outputs

        def counted(eng, d, values, src, w, h, outs, *a, **k):
            self.sizes += [dest[0].size for _k, dest in outs if dest is not None]
            return run(eng, d, values, src, w, h, outs, *a, **k)
        fx.Engine.run_outputs = counted
        self.addCleanup(setattr, fx.Engine, "run_outputs", run)

    def twice(self, draw):
        """draw() with the numbers as whole pictures and as pixels: the same, and the second way really was one."""
        with numbers_whole():
            old = draw()
        self.assertNotIn((1, 1), self.sizes)
        new = draw()
        self.assertIn((1, 1), self.sizes)
        self.sizes.clear()
        self.assertEqual(len(old), len(new))
        self.assertGreater(max(int(a.max()) for a in old), 100)
        for i, (a, b) in enumerate(zip(old, new)):
            self.assertTrue(np.array_equal(a, b), f"picture {i}: {int((a != b).sum()) if a.shape == b.shape else (a.shape, b.shape)}")

    def rendered(self, make, view, sizes=SIZES, fails=False, **kw):
        """The pictures of some moments by a renderer of its own (its cache starts empty and goes from one to the next)."""
        def draw():
            r = make()
            try:
                out = [pixels(r.render(view, f, w, h, alpha=True, **kw)) for w, h in sizes for f in FRAMES]
                self.assertEqual(bool(r.errors), fails, r.errors)
                return out
            finally:
                r.close()
        return draw

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_the_preview(self):
        for overscan in ("auto", 0, 25):
            p, e, ids = project_of(overscan)
            view = project.link(json.loads(project.dumps(project.link(p))))
            for kw in ({}, {"margin": .5}, {"region": (.1, .05, .9, .95)}):
                with self.subTest(overscan=overscan, **kw):
                    self.twice(self.rendered(glrender.make, view, SIZES if not kw else SIZES[:1], **kw))

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_the_viewer_in_the_preview(self):
        for name in ("m", "c", "t2"):
            p, e, ids = project_of("auto")
            ng.connect(e["graph"], ids[name], ng.add_node(e["graph"], {"type": ng.VIEWER}), "src")
            view = project.link(json.loads(project.dumps(project.link(p))))
            view["editing"] = True
            with self.subTest(viewed=name):
                self.twice(self.rendered(glrender.make, view, SIZES[:2]))

    def test_the_thumbnails(self):
        p, e, _ids = project_of("auto")
        view = project.link(json.loads(project.dumps(project.link(p))))
        view["editing"], view["thumbs"] = True, [e["id"]]
        for make in ([glrender.make] if HAVE_GL else []) + [render.Renderer]:
            got = []
            for whole in (True, False):
                r = make()
                with numbers_whole() if whole else contextlib.nullcontext():
                    got.append([(pixels(r.render(view, f, W, H, alpha=True)).tobytes(), copy.deepcopy(r.thumbs[e["id"]])) for f in FRAMES])
                r.close()
            with self.subTest(make=make.__name__):
                self.assertTrue(got[0] == got[1])
                self.assertGreater(len(got[0][0][1]), 8)

    def test_the_cpu_renderer(self):
        r = render.Renderer()
        if r.engine() is None:
            self.skipTest("no filters here")
        r.close()
        for overscan in ("auto", 0):
            view = project.link(json.loads(project.dumps(project.link(project_of(overscan)[0]))))
            with self.subTest(overscan=overscan):
                self.twice(self.rendered(render.Renderer, view, SIZES[:2]))

    def test_a_filter_that_does_not_compile(self):
        """The number it was given covers the whole picture still (the CPU renderer reads the effect's picture back as it is)."""
        for make in ([glrender.make] if HAVE_GL else []) + [render.Renderer]:
            for between, g, values, ids in before_a_broken_one(self):
                for overscan in (0, "auto", 25):
                    p, e, _ids = project_of(overscan)
                    e["graph"], e["params"] = g, {**values, ids["c"] + ".value": 0.7}
                    view = project.link(json.loads(project.dumps(project.link(p))))
                    with self.subTest(make=make.__name__, between=between, overscan=overscan):
                        self.twice(self.rendered(make, view, SIZES[:1], fails=True))

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_an_export(self):
        p, _e, _ids = project_of("auto")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            def draw():
                out = []
                done = renderexport.export(copy.deepcopy(p), os.path.join(tmp, "a.mp4"), (W, H), 30, 0, 9, {"crf": 20, "preset": "ultrafast"},
                                           cache_dir=tmp, spec={"audio": False}, on_picture=lambda i, img: out.append(pixels(img)))
                self.assertFalse(done["errors"])
                return out
            self.twice(draw)

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_kiaselive(self):
        for overscan in ("auto", 0):
            p, _e, _ids = project_of(overscan)
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                path = os.path.join(tmp, "live.kiasecut.json")
                project.save(p, path)

                def draw(size):
                    s = show.Show({"project": path, "compound": ""}, *size, 60.0)
                    try:
                        s.draw(0)
                        out = [s.draw(n) for n in (1, 2, 15, 33)]
                        self.assertEqual(s.errors(), [])
                        return out
                    finally:
                        s.close()
                for size in ((W, H), (W * 2, H * 2)):
                    with self.subTest(overscan=overscan, size=size):
                        self.twice(lambda: draw(size))


if __name__ == "__main__":
    unittest.main()
