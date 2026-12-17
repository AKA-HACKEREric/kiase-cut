"""Long playback through the CPU renderer (render.py) keeps its memory flat: a node effect let go of every texture it drew
into. Its result's texture never went back to the pool, and moderngl frees nothing when the Python object goes - a
picture-sized texture stayed on the card every frame (16 MB a frame at 1080p: tools/stress.py's 30-minute playback was
OOM-killed at 5.3 GB within three minutes, while the process's RSS stayed at 500 MB - the driver's buffers are shared
memory, counted by the systemd scope and in nobody's RSS).

A group / compound with effects of its own is drawn into a layer of all of it (its clips' own effects end at its edge, not
at the screen's); past render.LIVE_LAYER_PX only what shows and half as much again round it is drawn (KiaseDesign zoomed in
to 1600 % asked for a 20480 x 13440 layer and its copies: 5.5 GB, and the group was not drawn at all) - the same picture."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, nodegraph as ng, project, render  # noqa: E402
import stresskit as sk  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 640, 360
FRAMES = 200


def rss_mb():
    try:
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20
    except (OSError, ValueError, AttributeError):
        return None


def graph_project():
    """A clip with a node effect of three filters (blur, invert, swirl: what the stress test's video has)."""
    p = project.new(W, H, 30)
    c = sk.shape("c1", w=300.0, h=200.0)
    c["duration_us"] = 20 * sk.S
    c["transform"]["rotation"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [20 * sk.S, 360.0, 0, 0, 0, 0]]}
    p["tracks"] = [{"id": "t0", "kind": "video", "name": "V", "clips": [c]}]
    project.refresh_duration(p)
    p = project.link(p)
    e = edit.add_effect(p, "c1", fx.GRAPH)
    prev = "input"
    for i, ref in enumerate(("builtin:blur", "builtin:invert", "builtin:swirl")):
        nid = edit.add_graph_node(p, "c1", e["id"], {"type": ng.FILTER, "ref": ref}, i * 200.0, 0)
        edit.connect_graph(p, "c1", e["id"], prev, nid, "src")
        prev = nid
    edit.connect_graph(p, "c1", e["id"], prev, "output", "src")
    return p


class CpuRenderMemoryTests(unittest.TestCase):
    def setUp(self):
        self.r = render.Renderer()
        eng = self.r.engine()
        if eng is None or not hasattr(eng.ctx, "texture"):
            self.skipTest("needs OpenGL 3.3 (moderngl) for node effects")
        self.made = []
        real = eng.ctx.texture

        def texture(*a, **k):                 # (every texture made on the engine's context, to see which are let go of)
            t = real(*a, **k)
            self.made.append(t)
            return t
        eng.ctx.texture = texture
        self.addCleanup(lambda: vars(eng.ctx).pop("texture", None))
        self.p = graph_project()

    def alive(self):
        return sum(1 for t in self.made if type(t.mglo).__name__ != "InvalidObject")

    def test_node_effect_lets_go_of_its_textures_frame_after_frame(self):
        self.r.render(self.p, 0, W, H)
        first = self.alive()
        for f in range(1, 30):
            self.r.render(self.p, f, W, H)
        self.assertEqual(self.r.errors, [])
        self.assertGreater(len(self.made), 30)           # (the effect did run: a texture or more a frame)
        self.assertLessEqual(self.alive(), first, "textures left on the card grow with the frames drawn")

    def test_memory_stays_flat_over_a_few_hundred_frames(self):
        for f in range(20):                              # (caches, shaders, Python's own pools fill first)
            self.r.render(self.p, f, W, H)
        start = rss_mb()
        if start is None:
            self.skipTest("no /proc/self/statm")
        for f in range(20, 20 + FRAMES):
            self.r.render(self.p, f, W, H)
        grown = rss_mb() - start
        # one 640 x 360 half-float texture lost a frame is 1.8 MB: 360 MB over these frames with a software OpenGL (CI's
        # llvmpipe keeps textures in the process); on a real card it is in the driver's memory and only alive() sees it
        self.assertLess(grown, 60, f"RSS grew {grown:.0f} MB over {FRAMES} frames")
        self.assertLessEqual(self.alive(), 8)


def group_project(scale, inner=False):
    """A group of two shapes (inner: one with a blur of its own) that has a blur itself, `scale` times its size: the canvas
    shows a part of it."""
    p = project.new(W, H, 30)
    a = sk.shape("a", color="#3d7bd9", w=260.0, h=160.0, x=-0.2, y=0.1)
    b = sk.shape("b", "shape.circle", "#e8a33d", 150.0, 150.0, x=0.15, y=-0.1)
    p["tracks"] = [{"id": "t0", "kind": "video", "name": "V", "clips": [a]}, {"id": "t1", "kind": "video", "name": "V", "clips": [b]}]
    project.refresh_duration(p)
    p = project.link(p)
    edit.ROOTS.append(p)
    try:
        if inner:
            edit.add_effect(p, "b", "builtin:blur")
        g = edit.make_group(p, p, ["a", "b"])
        edit.add_effect(p, g["id"], "builtin:blur")
        edit.set_param(p, g["id"], "transform", "scale", scale, 0)
        edit.set_param(p, g["id"], "transform", "x", 0.3, 0)
    finally:
        edit.ROOTS.pop()
    return p


class GroupLayerTests(unittest.TestCase):
    """render.whole_or_near: the layer of a group with effects of its own."""

    def drawn(self, p, cap, **how):
        """(the picture, the px of the biggest layer a group's content was drawn into) with LIVE_LAYER_PX = cap."""
        r = render.Renderer()
        if r.engine() is None:
            self.skipTest("needs OpenGL (moderngl) for effects")
        sizes = []
        real = r.draw_content

        def draw_content(lp, *a, **k):
            sizes.append(lp.device().width() * lp.device().height())
            return real(lp, *a, **k)
        r.draw_content = draw_content
        was, render.LIVE_LAYER_PX = render.LIVE_LAYER_PX, cap
        try:
            img = r.render(p, 0, how.pop("w", W), how.pop("h", H), **how)
        finally:
            render.LIVE_LAYER_PX = was
        self.assertEqual(r.errors, [])
        return img, max(sizes)

    def test_a_layer_within_the_limit_is_the_whole_group_as_before(self):
        p = group_project(4.0)
        _img, px = self.drawn(p, render.LIVE_LAYER_PX)
        self.assertGreaterEqual(px, (4 * W) * (4 * H))             # (all of the group: 2560 x 1440)

    def test_past_the_limit_only_what_shows_and_round_it_is_drawn_and_the_picture_is_the_same(self):
        """Pixel for pixel; with an effect on a clip inside the group, which then works on a smaller picture, within one
        level of a colour (the shader's own rounding)."""
        for scale, how in ((4.0, {}), (6.5, {}), (4.0, {"margin": 0.25, "alpha": True}),
                           (4.0, {"w": 3 * W, "h": 3 * H, "region": (0.31, 0.42, 0.64, 0.77), "alpha": True})):
            for inner in (False, True):
                with self.subTest(scale=scale, how=how, inner=inner):
                    p = group_project(scale, inner)
                    whole, px_whole = self.drawn(p, 10 ** 12, **dict(how))
                    near, px_near = self.drawn(p, 1000, **dict(how))
                    self.assertEqual(whole.size(), near.size())
                    a, b = render.image_to_array(whole).astype(int), render.image_to_array(near).astype(int)
                    self.assertGreater(a[..., 3].max(), 0)             # (the group is in the picture)
                    self.assertLessEqual(abs(a - b).max(), 1 if inner else 0)
                    self.assertLess((abs(a - b).max(axis=2) > 0).mean(), 0.01)     # (an NVIDIA card on Windows rounds 0.4 % of them the other way; Mesa under 0.1 %)
                    self.assertLess(px_near, px_whole)
                    self.assertLessEqual(px_near, 4.3 * whole.width() * whole.height())    # (what shows and half as much again on every side)

    def test_what_shows_of_a_group_far_past_the_limit_is_drawn(self):
        """A layer of 40960 x 23040 px was asked for whole: more memory than there is, or no picture of the group at all."""
        p = group_project(64.0)
        img, px = self.drawn(p, render.LIVE_LAYER_PX)
        self.assertLessEqual(px, 4.3 * W * H)
        self.assertGreater(render.image_to_array(img)[H // 2, W // 2, 3], 0)


if __name__ == "__main__":
    unittest.main()
