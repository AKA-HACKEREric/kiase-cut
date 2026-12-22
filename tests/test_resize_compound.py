"""解析度… (edit.resize_compound): a compound changed to another size looks the same - its content scaled as a whole and kept in
the middle (what the new proportions leave over is empty) - whatever its clips are: text (px of a 1080-high canvas), a picture
(fitted into the canvas), a shape (canvas px), one bound to another (父子綁定), keyframes."""
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, fx, nodegraph, project, render, thumbnail  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])


def picture_file():
    im = QImage(100, 50, QImage.Format_RGB32)
    im.fill(QColor("#d03030"))
    for x in range(50, 100):
        for y in range(50):
            im.setPixelColor(x, y, QColor("#3050e0"))
    path = os.path.join(tempfile.mkdtemp(), "pic.png")
    im.save(path)
    return path


def scene():
    """A 640 x 360 project with a compound of its size holding a picture, a shape bound to it, a text with keyframes."""
    p = project.new(640, 360, 30.0)
    pic = clip("p", 0, 2 * S)
    pic.update(type="image", media={"path": picture_file(), "width": 100, "height": 50})
    pic["transform"].update(x=0.2, y=-0.1, scale=0.5, rotation=10.0, radius_tl=40.0)
    box = clip("b", 0, 2 * S)
    a = assets.make(assets.get("shape.rect"), "#30d050", "", 640, 360)
    a.update(w=80, h=40)
    box["asset"], box["media"] = a, {"path": "/none.svg", "width": 80, "height": 40}
    box["transform"].update(x=-0.5, y=0.4, pivot_x=0.05)
    p["tracks"] = [{"id": "t0", "kind": "video", "name": "V1", "clips": [pic]},
                   {"id": "t1", "kind": "video", "name": "V2", "clips": [box]}]
    project.link(p)
    edit.set_parent(p, "b", "p")
    t = edit.add_text(p, 0, "Hi", 2 * S)
    t["transform"].update(x=-0.3, y={"keys": [[0, 0.3, -0.1, 0.0, 0.1, 0.0], [S, -0.2, -0.1, 0.0, 0.1, 0.0]]},
                          shadow_on=True, shadow_x=8.0)
    c = edit.make_compound(p, p, ["p", "b", t["id"]])
    return p, c["compound_id"]


def draw(p, kid, w, h, frame=10):
    view = thumbnail.compound_view(p, p["compounds"][kid])
    img = render.Renderer().render(view, frame, w, h).convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3).astype(int)


class ResizeTests(unittest.TestCase):
    def check(self, size, out, part):
        p, kid = scene()
        before = draw(p, kid, 320, 180)
        self.assertGreater(before.max(), 100)                        # (something is drawn)
        edit.resize_compound(p, kid, size)
        self.assertEqual((p["compounds"][kid]["width"], p["compounds"][kid]["height"]), size)
        after = draw(p, kid, *out)
        y0, x0 = part
        got = after[y0:y0 + 180, x0:x0 + 320]
        diff = np.abs(got - before)
        self.assertLess(diff.mean(), 1.5, size)
        self.assertLess(np.percentile(diff, 99.5), 60, size)          # (an edge a pixel off here and there)
        rest = after.copy()
        rest[y0:y0 + 180, x0:x0 + 320] = 0
        self.assertLess(rest.max(), 8, size)                         # nothing outside it: the content kept its proportions

    def test_same_proportions_bigger(self):
        self.check((1280, 720), (320, 180), (0, 0))

    def test_square(self):
        self.check((360, 360), (320, 320), (70, 0))

    def test_wider(self):
        self.check((1280, 360), (640, 180), (0, 160))

    def test_scale_one_keeps_every_clip_its_size_and_its_place_from_the_middle(self):
        """scale=1.0 (KiaseDesign's artboards made bigger or smaller round their content): the canvas grows, the picture in
        its middle is the old one, px for px in size."""
        p, kid = scene()
        before = draw(p, kid, 640, 360)
        edit.resize_compound(p, kid, (960, 600), scale=1.0)
        self.assertEqual((p["compounds"][kid]["width"], p["compounds"][kid]["height"]), (960, 600))
        after = draw(p, kid, 960, 600)
        got = after[120:480, 160:800]                               # (the old canvas, in the middle of the new one)
        diff = np.abs(got - before)
        self.assertLess(diff.mean(), 1.5)
        self.assertLess(np.percentile(diff, 99.5), 60)              # (the text drawn anew: an edge a level off here and there)
        rest = after.copy()
        rest[120:480, 160:800] = 0
        self.assertLess(rest.max(), 8)
        edit.resize_compound(p, kid, (640, 360), scale=1.0)         # (and back: the same again)
        self.assertLess(np.abs(draw(p, kid, 640, 360) - before).mean(), 1.5)

    def test_same_proportions_changes_no_number(self):
        p, kid = scene()
        before = [dict(c.get("transform") or {}) for c in project.walk_clips(p["compounds"][kid]["tracks"])]
        edit.resize_compound(p, kid, (1920, 1080))
        after = [dict(c.get("transform") or {}) for c in project.walk_clips(p["compounds"][kid]["tracks"])]
        for b, a in zip(before, after):
            for k in ("x", "y", "radius_tl"):
                self.assertEqual(a.get(k), b.get(k))
        self.assertEqual([a["pivot_x"] for a in after if "pivot_x" in a], [round(0.05 / 3, 6)])     # (the shape is 80 px wide on a canvas
        # 3 times as wide: the same spot of it)

    def test_a_shape_turned_about_its_pivot_stays(self):
        """中心點 and 錨點 of clips that grow with the canvas (shapes, pictures of other proportions), bound ones too."""
        for size, out, part in (((1920, 1080), (320, 180), (0, 0)), ((640, 640), (320, 320), (70, 0))):
            for bound in (False, True):
                with self.subTest(size=size, bound=bound):
                    p, kid = scene()
                    clips = {c["id"]: c for c in project.walk_clips(p["compounds"][kid]["tracks"])}
                    if not bound:
                        edit.set_parent(p["compounds"][kid], "b", None)
                        clips["b"]["transform"].update(x=0.2, y=0.3, scale=1.4)
                    clips["b"]["transform"].update(rotation=70.0, pivot_x=0.3, pivot_y=-0.2, anchor_x=0.1)
                    clips["p"]["transform"].update(pivot_y=0.4)
                    before = draw(p, kid, 320, 180)
                    edit.resize_compound(p, kid, size)
                    after = draw(p, kid, *out)[part[0]:part[0] + 180]
                    self.assertLess(np.abs(after - before).mean(), 1.5)
                    self.assertLess(np.percentile(np.abs(after - before), 99), 60)

    def test_clip_showing_it_and_mask_take_new_proportions(self):
        p, kid = scene()
        other = clip("m", 0, 2 * S)
        other.update(type="image", media={"path": "/x.png", "width": 640, "height": 360})
        p["tracks"].append({"id": "t9", "kind": "video", "name": "V9", "clips": [other]})
        project.link(p)
        edit.set_mask(p, "m", "compound")
        m = other["mask"]
        edit.set_mask_compound(p, "m", kid, p["compounds"][kid])
        self.assertEqual((m["w"], m["h"]), (1.0, 1.0))
        edit.resize_compound(p, kid, (360, 360))
        self.assertEqual((m["w"], m["h"]), (0.5625, 1.0))

    def test_not_for_timelines_or_groups(self):
        p, _kid = scene()
        with self.assertRaises(edit.EditError):
            edit.resize_compound(p, "tl1", (100, 100))
        p["tracks"].append({"id": "tg", "kind": "video", "name": "V", "clips": [clip("g1", 0, S)]})
        project.link(p)
        g = edit.make_group(p, p, ["g1"])
        with self.assertRaises(edit.EditError):
            edit.resize_compound(p, g["compound_id"], (100, 100))


def blurred():
    """scene() with a blur on the picture."""
    p, kid = scene()
    comp = p["compounds"][kid]
    pic = next(c for c in project.walk_clips(comp["tracks"]) if c["id"] == "p")
    e = fx.new_effect("builtin:blur", "e1")
    e["params"].update(radius=12.0, radius_y=12.0)
    pic["effects"] = [e]
    return p, kid, pic


class EffectPxTests(unittest.TestCase):
    """同時縮放: the effects' px numbers (their filters' @px parameters) are scaled with the content."""

    def test_blur_looks_the_same(self):
        got = {}
        for scale_fx in (True, False):
            p, kid, pic = blurred()
            pic["effects"][0]["params"].update(radius=30.0, radius_y=30.0)
            before = draw(p, kid, 320, 180)
            edit.resize_compound(p, kid, (1280, 720), scale_fx)
            got[scale_fx] = np.abs(draw(p, kid, 320, 180) - before).mean()
        self.assertLess(got[True], 1.5)
        self.assertGreater(got[False], 3 * got[True])               # (the blur half as big: it shows)

    def test_numbers(self):
        p, kid, pic = blurred()
        pic["effects"][0]["params"]["radius"] = {"keys": [[0, 10.0, -1000, 2.0, 1000, 4.0], [S, 30.0, 0, 0, 0, 0]]}
        st = fx.new_effect("builtin:stroke_shadow", "e2")
        st["params"].update(size=5, offset=[3.0, -4.0])
        parts = fx.new_effect("builtin:particle_system", "e3")
        parts["params"]["size"] = 12.0
        pic["effects"] += [st, parts]
        edit.resize_compound(p, kid, (360, 360))                     # s = 0.5625, the height the same: px of a 1080-high canvas stay
        ps = pic["effects"][0]["params"]
        self.assertEqual(ps["radius"]["keys"][0][:6], [0, 5.625, -1000, 1.125, 1000, 2.25])
        self.assertEqual(ps["radius"]["keys"][1][1], 16.875)
        self.assertEqual(ps["radius_y"], 6.75)
        self.assertEqual(st["params"]["size"], 3)                    # (an int stays whole)
        self.assertEqual(st["params"]["offset"], [1.6875, -2.25])
        self.assertEqual(parts["params"]["size"], 12.0 * 0.5625)
        p, kid, pic = blurred()
        parts = fx.new_effect("builtin:particle_system", "e3")
        pic["effects"].append(parts)
        edit.resize_compound(p, kid, (1280, 720))                    # twice as big: px of a 1080-high canvas stay
        self.assertEqual(pic["effects"][0]["params"]["radius"], 24.0)
        self.assertEqual(parts["params"]["size"], fx.get("builtin:particle_system").params[[q.name for q in fx.get("builtin:particle_system").params].index("size")].default)

    def test_off_leaves_effects(self):
        p, kid, pic = blurred()
        edit.resize_compound(p, kid, (1280, 720), False)
        self.assertEqual(pic["effects"][0]["params"]["radius"], 12.0)

    def test_node_effect(self):
        """A node in a node effect, and the effect parameter a 參數輸入 gives into it."""
        p, kid, pic = blurred()
        e = fx.new_effect(fx.GRAPH, "g1")
        g = e["graph"]
        a = nodegraph.add_node(g, {"type": nodegraph.FILTER, "ref": "builtin:glow"}, 0.0, 0.0)
        b = nodegraph.add_node(g, {"type": nodegraph.FILTER, "ref": "builtin:rgb_shift"}, 0.0, 0.0)
        e["params"].update(nodegraph.default_params(g))
        pid = nodegraph.add_node(g, {"type": nodegraph.PARAMS}, 0.0, 0.0)
        nodegraph.expose(g, e["params"], pid, b, nodegraph.PARAM + "amount", e.get("sources"))
        out = next(x["name"] for x in nodegraph.exposed(g))
        e["params"][nodegraph.expose_key(out)] = 8.0
        e["params"][nodegraph.param_key(a, "radius")] = 30.0
        pic["effects"] = [e]
        edit.resize_compound(p, kid, (1280, 720))
        self.assertEqual(e["params"][nodegraph.param_key(a, "radius")], 60.0)
        self.assertEqual(e["params"][nodegraph.expose_key(out)], 16.0)
        self.assertEqual(e["params"][nodegraph.param_key(a, "threshold")], 0.6)       # (not px)

    def test_shadow_depth_camera(self):
        """A shadow and 沿路徑's 偏移 are px of a 1080-high canvas, z half-heights: the same height, they stay; a camera shows
        the content as big."""
        p, kid, pic = blurred()
        comp = p["compounds"][kid]
        t = next(c for c in project.walk_clips(comp["tracks"]) if c.get("type") == "text")
        pic["transform"]["z"] = 0.5
        comp["camera"] = {"on": True, "fov": 40.0, "x": 0.2, "z": -2.0, "aperture": 1.0}
        edit.resize_compound(p, kid, (1280, 360))                    # wider: s = 1, nothing changes
        self.assertEqual((t["transform"]["shadow_x"], pic["transform"]["z"], comp["camera"]["fov"]), (8.0, 0.5, 40.0))
        self.assertEqual(comp["camera"]["x"], 0.5 * 0.2)
        p, kid, pic = blurred()
        comp = p["compounds"][kid]
        t = next(c for c in project.walk_clips(comp["tracks"]) if c.get("type") == "text")
        pic["transform"]["z"] = 0.5
        comp["camera"] = {"on": True, "fov": 40.0, "z": -2.0}
        edit.resize_compound(p, kid, (360, 360))                     # square: 0.5625 as big, the height the same
        self.assertEqual(t["transform"]["shadow_x"], 4.5)
        self.assertEqual(pic["transform"]["z"], 0.28125)
        self.assertEqual(comp["camera"]["z"], -1.125)
        f0 = 180 / math.tan(math.radians(20))                        # focal px: 0.5625 as long on the new canvas
        f1 = 180 / math.tan(math.radians(comp["camera"]["fov"] / 2))
        self.assertAlmostEqual(f1, f0 * 0.5625, 3)


class DialogTests(unittest.TestCase):
    def test_scale_box(self):
        """同時縮放: on at first, only when changing the size of one there is."""
        from kiasecut.ui.project_dialogs import CompoundSizeDialog
        d = CompoundSizeDialog(None, "", 1920, 1080, current=(640, 360))
        self.assertTrue(d.scale_fx.isChecked())
        self.assertIsNotNone(d.scale_fx.parent())
        d = CompoundSizeDialog(None, "x", 1920, 1080)
        self.assertIsNone(d.scale_fx.parent())


class PxHeaderTests(unittest.TestCase):
    def test_marks(self):
        d = fx.parse("// @param r float 1 0 9\n// @param n int 1 0 9\n// @param k float 1 0 9\n// @px r n\n// @px 1080 k\n"
                     "vec4 effect(vec2 uv) { return src(uv); }", "x")
        self.assertIsNone(d.error)
        self.assertEqual([q.px for q in d.params], ["canvas", "canvas", "1080"])

    def test_wrong(self):
        for bad in ("// @px", "// @px nothing", "// @param b bool true\n// @px b"):
            d = fx.parse("// @param r float 1 0 9\n" + bad + "\nvec4 effect(vec2 uv) { return src(uv); }", "x")
            self.assertIsNotNone(d.error, bad)

    def test_built_in_ones_read(self):
        for ref in ("blur", "glow", "particle_system", "_shadow", "stroke_shadow"):
            d = fx.get("builtin:" + ref)
            self.assertIsNone(d.error)
            self.assertTrue(any(q.px for q in d.params), ref)


if __name__ == "__main__":
    unittest.main()
