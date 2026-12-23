"""匯出 SVG of a still clip (svgout.py, renderexport.svg_still): the drawing looks as the renderer draws the clip, its shapes and texts
stay vectors, and what SVG cannot draw - an effect, a soft mask, what works on all under it - is a picture, that layer alone, and told."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, fx, gpu, library, pathfollow, project, render, renderexport, svgout  # noqa: E402
from kiasecut.ui.still_dialog import StillDialog  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 640, 360
SEC = 1_000_000


def shape(p, key="shape.rect", x=0.0, y=0.0, w=200, h=120, color="#3366cc", **kw):
    """A built-in shape on a track of its own, on top."""
    q = assets.normalize(dict(assets.make(assets.get(key), color, "#ff8800", W, H), w=w, h=h, **kw))
    c = library.place_item(p, assets.item(q, "/nowhere.svg"), None, 0)
    c.update(asset=q, duration_us=SEC)
    c["transform"].update(x=x, y=y)
    return c


def words(p, text, x=0.0, y=0.0, **style):
    c = edit.add_text(p, 0, text, style=style)
    c["duration_us"] = SEC
    c["transform"].update(x=x, y=y)
    return c


def ready(p):
    v = project.link(json.loads(project.dumps(project.link(p))))
    pathfollow.resolve(v)
    return v


def drawn(p):
    r = render.Renderer()
    img = r.render(ready(p), 0, W, H, alpha=True)
    assert not r.errors, r.errors
    return img


def svg_drawn(text, w=W, h=H):
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    r = QSvgRenderer(QByteArray(text.encode("utf-8")))
    assert r.isValid()
    r.render(p)
    p.end()
    return img


def apart(a, b):
    """(how far two pictures are from each other on average, the part of their pixels that is far off)."""
    d = abs(render.image_to_array(a).astype(int) - render.image_to_array(b).astype(int)).max(axis=2)
    return d.mean(), (d > 60).mean()


class SvgOutTests(unittest.TestCase):
    def setUp(self):
        self.p = project.new(W, H, 30)

    def out(self, mean=0.8, far=0.006, **kw):
        """The SVG of the project, seen to look as it is drawn; (its text, what became pictures)."""
        text, notes = svgout.svg_text(ready(self.p), 0, 1.0, **kw)
        ET.fromstring(text)
        m, f = apart(drawn(self.p), svg_drawn(text))
        self.assertLess(m, mean)
        self.assertLess(f, far)
        ids = re.findall(r'\sid="([^"]*)"', text)
        self.assertEqual(len(ids), len(set(ids)))
        return text, notes

    def test_shapes_with_all_their_paint(self):
        shape(self.p, x=-.5, y=.4, radius=20, stroke_on=True, stroke=8)
        shape(self.p, "shape.circle", x=-.4, y=-.5, w=140, h=140, fill_type="gradient", fill_angle=45,
              fill_stops=[[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]])["transform"].update(rotation=30, scale=.8, opacity=.5)
        shape(self.p, "shape.heart", x=.5, w=120, h=120, stroke_on=True, stroke=10, stroke_align="center", stroke_dash="dash")["transform"]["flip_v"] = True
        text, notes = self.out()
        self.assertNotIn("<image", text)
        self.assertEqual(notes, [])
        self.assertIn('id="矩形"', text)                                    # (the layers' names)

    def test_texts_as_outlines(self):
        words(self.p, "Hello", y=.6, size=12, color=[1, .2, .2, 1])
        words(self.p, "Outside", x=-.4, size=12, stroke_on=True, stroke=6, stroke_align="outside", stroke_color=[0, 0, 0, 1])
        words(self.p, "Slant\ntwo", x=.5, size=10, italic_deg=20, underline=True, align="left")
        words(self.p, "Bold", x=-.5, y=-.6, size=12, bold=True, bg_on=True, bg_radius=8)
        words(self.p, "Fade", x=.4, y=-.6, size=12, fill_type="gradient", fill_stops=[[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]])
        text, notes = self.out(mean=4, far=.04)                              # (the edges of letters are drawn by another program)
        self.assertEqual(notes, [])
        self.assertNotIn("<image", text)
        self.assertNotIn("<text", text)

    def test_texts_as_words(self):
        c = words(self.p, "red <&> blue", size=10, color=[1, 0, 0, 1])
        c["text"]["styles"] = [{"range": [8, 12], "color": [0, 0, 1]}]
        words(self.p, "inside", y=-.5, size=10, stroke_on=True, stroke=4, stroke_align="inside")      # (has no <text> of its own)
        text, notes = svgout.svg_text(ready(self.p), 0, 1.0, outlines=False)
        root = ET.fromstring(text)
        said = ["".join(e.itertext()) for e in root.iter("{http://www.w3.org/2000/svg}text")]
        self.assertEqual(said, ["red <&> blue"])
        self.assertEqual([e.attrib["fill"] for e in root.iter("{http://www.w3.org/2000/svg}tspan")], ["#ff0000", "#0000ff"])
        self.assertEqual(notes, [])

    def test_hard_masks_stay_vectors_soft_ones_do_not(self):
        hard = dict(kind="circle", invert=False, cx=.2, cy=0, w=.6, h=.9, rotation=30, feather=0)
        shape(self.p, x=-.5, y=.4)["mask"] = hard
        shape(self.p, x=.5, y=.4)["mask"] = dict(hard, kind="rectangle", invert=True)
        text, notes = self.out()
        self.assertEqual((notes, "<image" in text), ([], False))
        shape(self.p, x=-.5, y=-.4)["mask"] = dict(hard, feather=.4)
        text, notes = self.out()
        self.assertEqual((notes, text.count("<image")), ([("矩形", "遮罩柔邊")], 1))
        self.p["tracks"][2]["clips"][0]["mask"]["enabled"] = False           # (off: cuts nothing)
        self.assertEqual(self.out()[1], [])

    def test_groups_and_compounds_are_gone_into(self):
        p = self.p
        g = edit.make_group(p, p, [shape(p, x=-.5)["id"], shape(p, "shape.circle", x=-.3, w=120, h=120, color="#ffcc00")["id"]])
        g["transform"].update(opacity=.5, scale=.8, rotation=15)
        k = edit.make_compound(p, p, [shape(p, x=.9, color="#22aa66")["id"], shape(p, "shape.star", x=.5, w=150, h=150)["id"]], 0, True)
        k["transform"].update(scale=.7, x=-.2, y=-.3)                        # (its rectangle reaches past its canvas: cut there)
        b = edit.make_group(p, p, [shape(p, "shape.circle", x=.4, y=.6, w=120, h=120)["id"], shape(p, x=.5, y=.5, w=120, h=60)["id"]])
        edit.set_group_boolean(p, b["id"], "subtract")
        text, notes = self.out()
        self.assertEqual((notes, "<image" in text), ([], False))
        self.assertEqual(text.count("<mask"), 1)

    def test_only_the_layer_svg_cannot_draw_is_a_picture(self):
        p = self.p
        a, b = shape(p, x=-.4), shape(p, "shape.circle", x=.4, w=120, h=120)
        edit.make_group(p, p, [a["id"], b["id"]])
        inner = edit.find(p, a["id"])[1]
        inner["effects"] = [fx.new_effect("builtin:invert", "e1")]
        text, notes = self.out(renderer=None)
        self.assertEqual(notes, [("矩形", "效果")])
        self.assertEqual((text.count("<image"), text.count("<path")), (1, 1))        # (the circle beside it stays one)
        inner["effects"][0]["disabled"] = True
        self.assertEqual(self.out()[1], [])

    def test_what_works_on_all_under_it_takes_it_along(self):
        shape(self.p, w=W, h=H, color="#ccaa88")
        shape(self.p, x=.3)["blend"] = "add"
        shape(self.p, "shape.circle", y=-.5, w=100, h=100)
        text, notes = self.out()
        self.assertEqual(notes, [("矩形", "混合模式")])
        self.assertEqual((text.count("<image"), text.count("<path")), (1, 1))        # (the two as one, the circle over them)

    def test_a_shadow_in_scaled_things_is_as_big_as_it_is(self):
        for make in (lambda ids: edit.make_group(self.p, self.p, ids), lambda ids: edit.make_compound(self.p, self.p, ids, 0, True)):
            for scale in (.5, 1.0):
                self.p = project.new(W, H, 30)
                a, b = shape(self.p), shape(self.p, "shape.star", x=.6, w=80, h=80)
                a["transform"].update(shadow_on=True, shadow_x=30, shadow_y=30, shadow_blur=4, shadow_opacity=1.0)
                make([a["id"], b["id"]])["transform"].update(scale=scale, x=.2)
                self.assertEqual(self.out(mean=.2, far=.001)[1], [("矩形", "效果")])

    def test_blend_modes_svg_has(self):
        shape(self.p, w=W, h=H, color="#ccaa88")
        shape(self.p, x=.3)["blend"] = "multiply"
        text, notes = svgout.svg_text(ready(self.p))                         # (Qt's SVG reader draws it without: not compared)
        self.assertEqual((text.count("mix-blend-mode:multiply"), text.count("<path") + text.count("<rect"), notes), (1, 2, []))


class FileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.p = project.new(W, H, 30)

    def test_photos_svg_pictures_and_the_background(self):
        im = QImage(300, 200, QImage.Format_RGB32)
        im.fill(QColor("#336699"))
        photo, icon = os.path.join(self.dir, "a.png"), os.path.join(self.dir, "b.svg")
        im.save(photo)
        with open(icon, "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#d02060" stroke-width="2"><circle cx="12" cy="12" r="9"/></svg>')
        for path, w, h, x in ((photo, 300, 200, -.5), (icon, 24, 24, .5)):
            c = library.place_item(self.p, {"kind": "image", "name": "pic", "path": path, "width": w, "height": h}, None, 0)
            c["duration_us"] = SEC
            c["transform"].update(x=x, scale=.4)
        k = edit.make_compound(self.p, self.p, [c["id"] for t in self.p["tracks"] for c in t["clips"]], 0, True)
        view, t = renderexport.static_view(self.p, k["compound"], None)
        for on in (False, gpu.enabled):
            was, gpu.enabled = gpu.enabled, on
            try:
                out = os.path.join(self.dir, "o.svg")
                errors, notes = renderexport.svg_still(view, t, out, 2.0, True, QColor("#102030"), self.dir)
                self.assertEqual((errors, notes), ([], []))                  # (a photo is no news)
                with open(out, encoding="utf-8") as fh:
                    text = fh.read()
                self.assertEqual((text.count("<image"), text.count("<circle")), (1, 1))
                pic = svg_drawn(text)
                self.assertEqual(pic.pixelColor(2, 2).name(), "#102030")
                self.assertEqual(pic.pixelColor(160, 180).name(), "#336699")
                flat = os.path.join(self.dir, "o.png")
                renderexport.still(view, t, (W, H), flat, False, QColor("#102030"), cache_dir=self.dir)
                m, f = apart(QImage(flat).convertToFormat(QImage.Format_ARGB32_Premultiplied), pic)
                self.assertLess(m, 0.8)
                self.assertLess(f, 0.006)
            finally:
                gpu.enabled = was

    def test_the_dialog(self):
        dlg = StillDialog(None, self.dir, W, H, {"format": ".svg", "scale": 1}, batch=["a"])
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.is_svg() and not dlg.outlines.isHidden() and dlg.alpha.isEnabled() and not dlg.quality.isEnabled())
        dlg.outlines.setChecked(False)
        st = dlg.options()[-1]
        self.assertEqual((st["format"], st["outlines"]), (".svg", False))
        dlg.fmt.setCurrentIndex(dlg.fmt.findData(".png"))
        self.assertTrue(dlg.outlines.isHidden())


if __name__ == "__main__":
    unittest.main()
