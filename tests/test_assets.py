"""Built-in assets (內建素材): every preset makes a valid SVG of its size, parameters can be
edited and keyframed, asset clips are drawn at their own size from their parameters; X / Y
scale, linked and not."""
import os
import shutil
import sys
import tempfile
import unittest

import shiboken6

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, curves, edit, library, project, svgimage  # noqa: E402
from test_edit import S, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def changed(p, **fields):
    """Asset parameters p with some fields set (as the inspector would)."""
    return assets.normalize(dict(p, **fields))


def pixel(path, x, y, w):
    return svgimage.raster(path, w).pixelColor(x, y)


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_edge_fade_goes_inward_on_every_basic_shape(self):
        from kiasecut import render
        r = render.Renderer()
        for key in ("shape.rect", "shape.circle", "shape.hexagon", "shape.star", "shape.heart", "shape.arrow", "shape.parallelogram"):
            a = assets.get(key)
            self.assertIsNotNone(a, key)
            p = assets.at(assets.make(a, "#ffffff", "#000000", 200, 200), 0)
            self.assertIn("fade", assets.fields_of(p["family"]), key)
            p["fade"] = 40
            self.assertEqual(assets.overflow(p), 0.0, key)                    # (inward: the frame stays the same)
            self.assertNotIn("Blur", assets.svg(p, part="fill"), key)          # (no filter: those cost speed)
            im = r.asset(p, 200, 200)
            self.assertGreater(im.pixelColor(im.width() // 2, im.height() // 2).alpha(), 200, key)
        p = assets.at(assets.make(assets.get("shape.rect"), "#ffffff", "#000000", 200, 200), 0)
        p["fade"] = 40
        im = r.asset(p, 200, 200)
        row = [im.pixelColor(x, im.height() // 2).alpha() for x in range(0, im.width() // 2)]
        self.assertGreater(row[-1], 250)                                       # solid in the middle
        self.assertLess(row[0], 30)                                            # clear at the edge
        self.assertEqual(row, sorted(row))                                     # a steady rise between
        self.assertLessEqual(max(b - a for a, b in zip(row, row[1:])), 10)      # in small steps (no bands)
        p["stroke_on"], p["stroke"], p["stroke_color"] = True, 10, "#ff0000"
        im = r.asset(p, 200, 200)
        self.assertGreater(im.pixelColor(im.width() // 2, 2).alpha(), 250)     # the outline stays whole

    def test_edge_fade_is_as_wide_on_a_picture_cut_to_the_largest_size(self):
        """A shape asked for larger than svgimage.MAX_PX is drawn at MAX_PX: its fade reached as far as on the size asked
        for, 2 - 4 times too wide on the picture drawn."""
        from unittest import mock
        from kiasecut import render, svgimage

        def half(side):
            p = assets.at(assets.make(assets.get("shape.rect"), "#ffffff", "#000000", 200, 200), 0)
            p["fade"] = 40
            im = render.Renderer().asset(p, side, side)
            y, mid = im.height() // 2, im.pixelColor(im.width() // 2, im.height() // 2).alpha()
            return next(x for x in range(im.width() // 2) if im.pixelColor(x, y).alpha() >= mid / 2) / im.width(), im.width()
        with mock.patch.object(svgimage, "MAX_PX", 256):
            (small, w1), (large, w2) = half(256), half(1024)
        self.assertEqual((w1, w2), (256, 256))
        self.assertAlmostEqual(small, 0.1, delta=0.01)
        self.assertAlmostEqual(large, small, delta=0.01)

    def test_grid_has_edge_fade_towards_the_frames_edge(self):
        from kiasecut import render
        p = assets.at(assets.make(assets.get("shape.grid"), "#ffffff", "#000000", 400, 400), 0)
        self.assertIn("fade", assets.fields_of("grid"))
        r = render.Renderer()
        plain = r.asset(p, 400, 400)
        p["fade"] = 60
        faded = r.asset(p, 400, 400)                                            # (the cache told them apart)
        w, h = plain.width(), plain.height()
        edge = sum(plain.pixelColor(x, 0).alpha() for x in range(w))
        self.assertGreater(edge, 0)                                             # (the grid's top line)
        self.assertLess(sum(faded.pixelColor(x, 0).alpha() for x in range(w)), edge / 10)
        mid = [(x, y) for x in range(w // 2 - 40, w // 2 + 40) for y in range(h // 2 - 40, h // 2 + 40) if plain.pixelColor(x, y).alpha() > 200]
        self.assertTrue(mid)
        x, y = mid[0]
        self.assertGreater(faded.pixelColor(x, y).alpha(), 200)                 # (whole in the middle)

    def test_every_preset_is_a_picture(self):
        for a in assets.ASSETS:
            p = assets.make(a, "#3366ff", "#ff336680", 1920, 1080)
            path = assets.store(self.dir, p)
            info = library.probe(path)
            self.assertEqual(info["kind"], "image", a.key)
            self.assertEqual((info["width"], info["height"]), (p["w"], p["h"]), a.key)
            if a.cat not in ("shape", "empty"):             # fills the canvas
                self.assertEqual((p["w"], p["h"]), (1920, 1080), a.key)
            img = svgimage.raster(path, 64)
            if a.cat in ("empty", "path", "particle"):      # nothing to see in the file (a pen path has no nodes yet; particles are drawn at each moment)
                self.assertEqual(sum(img.pixelColor(x, y).alpha() for x in range(0, 64, 4) for y in range(0, img.height(), 2)), 0)
                continue
            self.assertGreater(sum(img.pixelColor(x, y).alpha() for x in range(0, 64, 4)
                                   for y in range(0, img.height(), 2)), 0, a.key)
            for fill, align in ((True, "inside"), (False, "inside"), (True, "outside")):     # outlines too
                if "fill" in p:
                    q = changed(p, fill=fill, stroke_on=True, stroke=30, stroke_align=align, join="round", w=300, h=120)
                    pad = 30 if align == "outside" else 0      # (an outline outside makes the picture larger)
                    self.assertEqual(svgimage.size(assets.store(self.dir, q)), (300 + 2 * pad, 120 + 2 * pad), a.key)

    def test_colours_and_parameters(self):
        p = assets.make(assets.get("solid.custom"), "#ff0000", "#000000", 16, 9)
        self.assertEqual(pixel(assets.store(self.dir, p), 8, 4, 16).name(), "#ff0000")
        red = assets.make(assets.get("solid.3"), "#00ff00", "#000000", 16, 9)   # a preset keeps its colour
        self.assertEqual(pixel(assets.store(self.dir, red), 8, 4, 16).name(), "#e53935")
        g = assets.make(assets.get("gradient.custom.0"), "#000000", "#ffffff", 100, 10)
        self.assertLess(pixel(assets.store(self.dir, g), 2, 5, 100).red(), 30)
        self.assertGreater(pixel(assets.store(self.dir, g), 97, 5, 100).red(), 225)
        flipped = changed(g, angle=180)
        self.assertGreater(pixel(assets.store(self.dir, flipped), 2, 5, 100).red(), 225)
        ring = changed(assets.make(assets.get("shape.circle"), "#ffffff", "", 1920, 1080),
                       w=100, h=100, fill=False, stroke_on=True, stroke=10)
        self.assertEqual(pixel(assets.store(self.dir, ring), 50, 50, 100).alpha(), 0)    # hollow
        self.assertEqual(pixel(assets.store(self.dir, ring), 50, 3, 100).alpha(), 255)
        disc = changed(ring, fill=True, stroke_on=False)
        self.assertEqual(pixel(assets.store(self.dir, disc), 50, 50, 100).alpha(), 255)

    def test_normalize(self):
        p = changed(assets.make(assets.get("shape.star"), "#fff", "", 1920, 1080),
                    points=999, w=-5, color="nope", radius=3)
        self.assertEqual((p["points"], p["w"], p["color"]), (100, 0, [1.0, 1.0, 1.0, 1.0]))      # (a shape can be 0 wide or high)
        self.assertEqual(p["radius"], 3)                  # stars' corners are rounded
        heart = changed(assets.make(assets.get("shape.heart"), "#fff", "", 1920, 1080), radius=3)
        self.assertNotIn("radius", heart)                 # hearts have no corners
        self.assertEqual(assets.at(p, 0)["color"], "#ffffff")
        self.assertEqual(assets.to_rgba("#ff000080")[3], 128 / 255)
        self.assertEqual(assets.hex_of([1, 0, 0, 0.5]), "#ff000080")

    def test_star_round_corners(self):
        """A star's corners rounded by radius px: its tips pulled in, its middle still filled."""
        star = changed(assets.make(assets.get("shape.star"), "#ffffff", "", 1080, 1080), w=200, h=200)
        sharp, round_ = assets.store(self.dir, star), assets.store(self.dir, changed(star, radius=10))
        self.assertEqual(pixel(sharp, 100, 12, 200).alpha(), 255)          # the top tip
        self.assertEqual(pixel(round_, 100, 12, 200).alpha(), 0)
        self.assertEqual(pixel(round_, 100, 110, 200).alpha(), 255)
        self.assertIn(" A10 10 ", assets.outline_d(assets.at(changed(star, radius=10), 0), 200, 200))
        huge = assets.outline_d(assets.at(changed(star, radius=100000), 0), 200, 200)
        self.assertNotIn("nan", huge)                                     # (no more than the sides allow)

    def test_fill_and_outline(self):
        """Fill and outline together, the outline inside / on / outside the edge, none at 0 px."""
        base = changed(assets.make(assets.get("shape.rect"), "#ff0000", "#0000ff", 1080, 1080), w=100, h=100,
                       stroke_on=True, stroke=10)

        def at(p, x, y):                                 # (x, y) in the frame's own px
            q = assets.at(p, 0)
            pad = assets.overflow(q)
            img = svgimage.raster_text(assets.svg(q), q["w"] + 2 * pad, q["h"] + 2 * pad)
            return img.pixelColor(round(x + pad), round(y + pad))
        for align, inside, outside in (("inside", "#0000ff", None), ("center", "#0000ff", "#0000ff"),
                                       ("outside", "#ff0000", "#0000ff")):
            p = changed(base, stroke_align=align)
            self.assertEqual(at(p, 50, 50).name(), "#ff0000", align)      # the fill
            self.assertEqual(at(p, 2, 50).name(), inside, align)
            if outside:
                self.assertEqual(at(p, -3, 50).name(), outside, align)
        self.assertEqual(assets.overflow(assets.at(changed(base, stroke_align="outside", join="miter"), 0)),
                         10 * assets.MITER_LIMIT)
        none = changed(base, fill=False, stroke=0)
        self.assertEqual(at(none, 2, 50).alpha(), 0)

    def test_corner_frame(self):
        from kiasecut import vector
        p = assets.make(assets.get("shape.corners"), "#000000", "#ffffff", 1920, 1080)
        q = assets.at(p, 0)
        box = lambda q: vector.parse_d(assets.outline_d(q, q["w"], q["h"]))
        path = box(q)
        self.assertEqual((path.boundingRect().width(), path.boundingRect().height()), (960, 540))
        from PySide6.QtCore import QPointF
        for x, y in ((50, 6), (6, 50), (910, 6), (954, 490), (50, 534)):          # on the bars
            self.assertTrue(path.contains(QPointF(x, y)), (x, y))
        for x, y in ((480, 6), (6, 270), (50, 50), (480, 270)):                    # between them, and inside
            self.assertFalse(path.contains(QPointF(x, y)), (x, y))
        self.assertTrue(box(dict(q, armx=2000)).contains(QPointF(480, 6)))        # long arms meet half way
        self.assertFalse(box(dict(q, ctl=False)).contains(QPointF(50, 6)))
        self.assertEqual(assets.outline_d(dict(q, armx=0, army=0), 960, 540), "")  # keyframed from 0: they grow
        self.assertGreater(box(dict(q, radius=60)).elementCount(), path.elementCount())
        self.assertFalse(box(dict(q, radius=60)).contains(QPointF(3, 3)))

    def test_grid_lines_and_cells(self):
        p = assets.make(assets.get("shape.grid"), "#ffffff", "", 1080, 1080)
        self.assertEqual((p["gcols"], p["grows"]), (16, 9))
        path = assets.store(self.dir, changed(p, w=400, h=400, gcols=4, grows=4, gline=8, gleft=True, gright=True, gtop=True, gbottom=True))
        self.assertEqual(pixel(path, 50, 50, 400).alpha(), 0)         # inside a cell: nothing
        self.assertGreater(pixel(path, 100, 200, 400).alpha(), 200)   # on the middle line
        self.assertGreater(pixel(path, 2, 50, 400).alpha(), 200)      # the outer edge
        path = assets.store(self.dir, changed(p, w=400, h=400, gcols=4, grows=4, gline=8, gleft=False))
        self.assertEqual(pixel(path, 2, 50, 400).alpha(), 0)                # no left edge,
        self.assertGreater(pixel(path, 397, 50, 400).alpha(), 200)          # the right one stays
        path = assets.store(self.dir, assets.normalize(dict(p, w=400, h=400, gcols=4, grows=4, gline=8, gborder=False)))
        self.assertEqual(pixel(path, 397, 50, 400).alpha(), 0)              # (the old single switch: all four)
        path = assets.store(self.dir, changed(p, w=400, h=400, gcols=2, grows=1, gline=8, gratio=1.0))
        self.assertEqual(pixel(path, 200, 5, 400).alpha(), 0)         # square cells: two of 200, centred (above them: empty)
        self.assertGreater(pixel(path, 200, 100, 400).alpha(), 200)

    def test_arc_ring_and_parallelogram(self):
        e = changed(assets.make(assets.get("shape.circle"), "#ffffff", "", 1080, 1080), w=100, h=100)
        ring = changed(e, ratio=50)
        self.assertEqual(pixel(assets.store(self.dir, ring), 50, 50, 100).alpha(), 0)
        self.assertEqual(pixel(assets.store(self.dir, ring), 50, 10, 100).alpha(), 255)
        whole = changed(e, ratio=100, stroke_on=True, stroke=4, stroke_align="center")
        self.assertEqual(whole["ratio"], 100)                    # all the way: only the outline is left
        self.assertEqual(pixel(assets.store(self.dir, whole), 50, 20, 100).alpha(), 0)
        self.assertEqual(pixel(assets.store(self.dir, whole), 50, 7, 100).alpha(), 255)    # (the box has a margin)
        quarter = changed(e, arc_start=0, arc_sweep=25)          # 3 to 6 o'clock
        self.assertEqual(pixel(assets.store(self.dir, quarter), 70, 70, 100).alpha(), 255)
        self.assertEqual(pixel(assets.store(self.dir, quarter), 30, 30, 100).alpha(), 0)
        para = changed(assets.make(assets.get("shape.parallelogram"), "#ffffff", "", 1080, 1080),
                       w=200, h=100, skew=30)
        self.assertEqual(pixel(assets.store(self.dir, para), 3, 3, 200).alpha(), 0)
        self.assertEqual(pixel(assets.store(self.dir, para), 3, 97, 200).alpha(), 255)

    def test_older_outlines(self):
        old = {"key": "shape.ring", "family": "ellipse", "w": 100, "h": 100, "color": "#00ff00",
               "outline": True, "stroke": 10}
        p = assets.normalize(old)
        self.assertEqual((p["fill"], p["stroke_on"], p["stroke_color"]), (False, True, [0.0, 1.0, 0.0, 1.0]))
        self.assertNotIn("outline", p)
        self.assertEqual(pixel(assets.store(self.dir, p), 50, 50, 100).alpha(), 0)

    def test_store_reuses(self):
        p = assets.make(assets.get("shape.circle"), "#ffffff", "#000000", 1920, 1080)
        a, b = assets.store(self.dir, p), assets.store(self.dir, dict(p))
        self.assertEqual(a, b)
        self.assertNotEqual(a, assets.store(self.dir, changed(p, w=401)))
        self.assertEqual(len(os.listdir(os.path.join(self.dir, assets.FOLDER))), 2)

    def test_restore(self):
        p = assets.make(assets.get("shape.heart"), "#ff0000", "", 1920, 1080)
        c = {"id": "c", "asset": p, "media": {"path": "/gone/heart.svg", "width": 1, "height": 1}}
        moved = assets.restore([c], self.dir)
        self.assertEqual(moved[0][0], "/gone/heart.svg")
        self.assertTrue(os.path.exists(c["media"]["path"]))
        self.assertEqual((c["media"]["width"], c["media"]["height"]), (400, 400))
        self.assertEqual(assets.restore([c], self.dir), [])

    def test_ident(self):
        a, c1, c2 = assets.parse(assets.ident("shape.star", "#AABBCC", "#11223344"))
        self.assertEqual((a.key, c1, c2), ("shape.star", "#aabbcc", "#11223344"))
        self.assertEqual(assets.parse("asset:shape.star:junk")[1:], ("#ffffff", "#000000"))
        self.assertIsNone(assets.parse("asset:nope"))
        self.assertIsNone(assets.parse("mabc"))

    def test_asset_clip_edits(self):
        p = proj()
        params = assets.make(assets.get("shape.rect"), "#ffffff", "", 1920, 1080)
        c = edit.find(p, "c1")[1]
        edit.replace_media(p, "c1", assets.item(params, "/a.svg"), params)
        self.assertEqual(c["asset"]["family"], "rect")
        self.assertEqual(project.picture_size(c, 1920, 1080), (400, 400))      # own size, not fitted
        self.assertEqual(project.picture_size(c, 1920, 1080, 2.0), (800, 800))
        edit.set_param(p, "c1", "asset", "w", 600, 0)
        self.assertEqual(project.picture_size(c, 1920, 1080), (600, 400))
        edit.set_param(p, "c1", "asset", "radius", 99999, 0)                 # typed past the soft limit
        self.assertEqual(c["asset"]["radius"], 99999)
        edit.set_param(p, "c1", "asset", "radius", -5, 0)                    # never below the hard one
        self.assertEqual(c["asset"]["radius"], 0)
        edit.set_param(p, "c1", "asset", "color", "#00ff00", 0)
        self.assertEqual(c["asset"]["color"], [0.0, 1.0, 0.0, 1.0])
        with self.assertRaises(edit.EditError):
            edit.set_param(p, "c1", "asset", "points", 5, 0)                 # a rectangle has none
        edit.replace_media(p, "c1", {"kind": "image", "path": "/x.png", "width": 100, "height": 50})
        self.assertNotIn("asset", c)
        self.assertEqual(project.picture_size(c, 1920, 1080), (1920, 960))
        with self.assertRaises(edit.EditError):
            edit.set_param(p, "c1", "asset", "w", 600, 0)

    def test_keyframes(self):
        from kiasecut import renderexport
        p = proj()
        params = assets.make(assets.get("shape.rect"), "#ff0000", "", 1920, 1080)
        edit.replace_media(p, "c1", assets.item(params, "/a.svg"), params)
        c = edit.find(p, "c1")[1]
        self.assertFalse(renderexport.needs_renderer(p))
        for g, k in (("asset", "w"), ("asset", "color")):
            edit.toggle_key(p, "c1", g, k, 0)
        edit.set_param(p, "c1", "asset", "w", 800, S)                     # a second key at 1 s
        edit.set_param(p, "c1", "asset", "color", [0, 0, 1, 1], S)
        self.assertEqual(project.picture_size(c, 1920, 1080, t=S // 2), (600, 400))
        self.assertEqual(assets.at(c["asset"], S)["color"], "#0000ff")
        self.assertEqual(edit.key_times(c), [0, S])                       # shown on the timeline
        self.assertTrue(renderexport.needs_renderer(p))                    # MLT cannot animate it
        for t in (S, 0):                                                   # the last key goes: a value again
            edit.toggle_key(p, "c1", "asset", "color", t)
        self.assertEqual(c["asset"]["color"], [1.0, 0.0, 0.0, 1.0])
        right = edit.split(p, "c1", S // 2)                                # keys follow a split
        self.assertEqual(project.picture_size(right, 1920, 1080), (600, 400))

    def test_outline_outside_is_drawn(self):
        """An outline outside the edge shows past the shape's frame; it goes to the own renderer."""
        from kiasecut import render, renderexport
        p = proj()
        p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
        params = changed(assets.make(assets.get("shape.rect"), "#ff0000", "#0000ff", 1920, 1080),
                         w=400, h=400, stroke_on=True, stroke=40, stroke_align="outside", join="round")
        edit.replace_media(p, "c1", assets.item(params, "/nowhere.svg"), params)
        self.assertTrue(renderexport.needs_renderer(p))
        img = render.Renderer().render(p, 0, 1920, 1080)
        self.assertEqual(img.pixelColor(960, 540).name(), "#ff0000")              # the fill
        self.assertEqual(img.pixelColor(960 - 200 - 20, 540).name(), "#0000ff")   # 20 px outside the frame
        self.assertEqual(img.pixelColor(960 - 200 - 60, 540).name(), "#000000")   # past the outline

    def test_drawn_from_parameters(self):
        from kiasecut import render
        p = proj()
        p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
        params = assets.make(assets.get("solid.custom"), "#ff0000", "", 1920, 1080)
        edit.replace_media(p, "c1", assets.item(params, "/nowhere.svg"), params)   # no file needed
        edit.toggle_key(p, "c1", "asset", "color", 0)
        edit.set_param(p, "c1", "asset", "color", [0, 0, 1, 1], S)
        r = render.Renderer()
        fps = p["fps"]
        a = r.render(p, 0, 64, 36).pixelColor(32, 18)
        b = r.render(p, round(fps), 64, 36).pixelColor(32, 18)
        self.assertEqual((a.red(), a.blue()), (255, 0))
        self.assertEqual((b.red(), b.blue()), (0, 255))
        self.assertFalse(r.errors)

    def test_empties_show_only_while_selected(self):
        from kiasecut import render
        keys = [a.key for a in assets.ASSETS if a.cat == "empty"]
        self.assertGreaterEqual(len(keys), 3)
        full = assets.make(assets.get("empty.full"), "", "", 1920, 1080)
        self.assertEqual((full["w"], full["h"]), (1920, 1080))
        small = assets.make(assets.get("empty.small"), "", "", 1920, 1080)
        self.assertEqual((small["w"], small["h"]), (100, 100))
        p = proj()
        p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
        edit.replace_media(p, "c1", assets.item(full, "/nowhere.svg"), full)
        r = render.Renderer()
        dark = r.render(p, 0, 64, 36).pixelColor(32, 18)
        self.assertEqual((dark.red(), dark.green(), dark.blue()), (0, 0, 0))     # nothing in the output
        p["editing"] = True
        unpicked = r.render(p, 0, 64, 36)
        self.assertEqual(max(unpicked.pixelColor(x, y).red() for x in range(64) for y in range(36)), 0)   # not picked: still nothing
        p["selected"] = ["c1"]
        seen = r.render(p, 0, 64, 36)
        self.assertGreater(max(seen.pixelColor(x, y).red() for x in range(64) for y in range(36)), 40)   # its frame in the preview
        self.assertFalse(r.errors)

    def test_export_static_asset(self):
        from kiasecut import build
        p = proj()
        params = assets.make(assets.get("shape.star"), "#ff0000", "", 1920, 1080)
        edit.replace_media(p, "c1", assets.item(params, "/nowhere.svg"), params)
        doc = build.Builder(p, self.dir).document()                       # drawn from the parameters
        self.assertIn(".png", doc)

    def test_panel(self):
        from kiasecut.ui.assets_panel import AssetsPanel
        from kiasecut.ui.timeline import MEDIA_MIME
        panel = AssetsPanel()
        got = []
        panel.addRequested.connect(got.append)
        lst = panel.lists["shape"]
        self.assertEqual(lst.count(), sum(a.cat == "shape" for a in assets.ASSETS))
        md = lst.mimeData([lst.item(0)])
        self.assertEqual(bytes(md.data(MEDIA_MIME)).decode(), "asset:shape.rect:#ffffff:#000000")
        panel.colors = ["#ff0000", "#00ff00"]
        panel.refresh()
        lst.itemDoubleClicked.emit(lst.item(0))
        self.assertEqual(got, ["asset:shape.rect:#ff0000:#00ff00"])

    def test_basic_solids_and_shapes_can_be_solids_and_the_inspector_shows_it(self):
        import types
        from kiasecut import edit, mesh, mesh3d
        from kiasecut.ui.assets_panel import ROLE_KEY, AssetsPanel
        from kiasecut.ui.inspector import Inspector
        from kiasecut.ui.main_window import MainWindow
        panel = AssetsPanel()
        idents = [panel.ident(panel.lists["scene3d"].item(i).data(ROLE_KEY)) for i in range(panel.lists["scene3d"].count())]
        self.assertTrue(all(f"scene3d:{k}" in idents for k in mesh.PRIMITIVES), idents)
        level = proj()
        empty = assets.make(assets.get("empty.small"), "#ffffff", "#000000", 3840, 2160)
        torus = edit.new_primitive(level, "torus", empty, "e.png", 0, color="#ff0000")
        self.assertEqual((torus["asset"]["w"], torus["asset"]["h"], torus["solid"]["depth"]), (800, 800, 100.0))   # (sizes: of its canvas)
        self.assertEqual((torus["name"], mesh3d.primitive(torus), mesh3d.on(torus)), ("圓環", "torus", True))
        edit.set_param(level, torus["id"], "solid", "depth", 60.0, 0)
        self.assertEqual(torus["solid"]["depth"], 60.0)
        star = {"id": "s", "type": "image", "name": "s", "start_us": 0, "duration_us": 1_000_000, "source_start_us": 0, "transform": {},
                "media": {"path": "s.png", "width": 100, "height": 100},
                "asset": assets.make(assets.get("shape.star"), "#ffffff", "#000000", 1920, 1080)}
        self.assertTrue(mesh3d.can(star) and not mesh3d.on(star))
        gradient = dict(star, asset={"family": "gradient"})
        self.assertFalse(mesh3d.can(gradient))
        inspector = Inspector()
        inspector.scene_check = lambda c: True
        for clip, switch in ((torus, False), (star, True), (gradient | {"asset": assets.make(assets.get("empty.small"), "#fff", "#000", 1920, 1080)}, None)):
            inspector.show_clip(clip, 0, 30)
            if switch is not None:
                self.assertIn("solid_advanced", inspector.widgets)
                self.assertEqual("solid_on" in inspector.widgets, switch)
                self.assertEqual(("solid", "bevel") in inspector.widgets, switch)          # (a torus has no edges to round)
            else:
                self.assertNotIn("solid_advanced", inspector.widgets)                       # (a plain 空物體 is no solid)
        placed = []
        h = types.SimpleNamespace(ensure_project=lambda: True, apply=lambda _n, fn, select=None: placed.append(fn(proj())),
                                  assets=panel, new_asset=lambda ident: (empty, "e.png"), view=lambda: {"tracks": [], "camera": {"on": True}})
        MainWindow.place_asset(h, "scene3d:cube", "", 500_000)
        self.assertEqual((placed[0]["name"], placed[0]["solid"]["prim"]), ("立方體", "cube"))

    def test_a_model_file_dropped_in_is_imported_onto_the_timeline(self):
        import types
        from unittest import mock
        from kiasecut import mesh3d
        from kiasecut.ui.assets_panel import AssetsPanel
        from kiasecut.ui.inspector import Inspector
        from kiasecut.ui.main_window import MainWindow
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "slab.obj")
            with open(path, "w") as f:
                f.write("v 0 0 0\nv 4 0 0\nv 4 2 0\nv 0 2 1\nf 1 2 3 4\n")
            empty = assets.make(assets.get("empty.small"), "#ffffff", "#000000", 1920, 1080)
            level, said = proj(), []
            h = types.SimpleNamespace(
                ensure_project=lambda: True, proj=level, status=mock.MagicMock(), assets=AssetsPanel(), new_asset=lambda ident: (empty, "e.png"),
                asset_media_dir=lambda: d, view=lambda: {"tracks": [], "camera": {"on": True}},
                statusBar=lambda: types.SimpleNamespace(showMessage=lambda text, *a: said.append(text)),
                run_task=lambda _what, work, done, failed, progress=None: done(work(lambda p: None)),
                apply=lambda _n, fn, select=None: said.append(fn(level)), edge_us=lambda: 250_000)
            h.import_models = lambda *a: MainWindow.import_models(h, *a)
            MainWindow.drop_files(h, [path], None)                                 # (nothing but a model: no media import)
            (c,), = [x for x in said if isinstance(x, list)]
            self.assertEqual((c["name"], c["start_us"], mesh3d.primitive(c)), ("slab", 250_000, "model"))
            self.assertEqual((c["asset"]["w"], c["asset"]["h"], c["solid"]["depth"]), (600, 300, 150.0))
            self.assertTrue(os.path.isfile(c["solid"]["model"]) and c["solid"]["model"].endswith(".kmodel"))
            inspector = Inspector()
            inspector.scene_check = lambda k: True
            inspector.show_clip(c, 250_000, 30)
            self.assertIn(("solid", "depth"), inspector.widgets)
            self.assertNotIn(("solid", "metallic"), inspector.widgets)                  # (a model has its own materials)
            self.assertEqual(inspector.widgets["solid_surface"].text(), "選擇圖片或影片…")
            inspector.show_clip(dict(c, solid=dict(c["solid"], surface="/a/b.png")), 250_000, 30)
            self.assertEqual(inspector.widgets["solid_surface"].text(), "b.png")

    def test_shadow_settings_of_lights_and_clips(self):
        from kiasecut import edit, lights
        from kiasecut.ui.inspector import Inspector
        level = proj()
        empty = assets.make(assets.get("empty.small"), "#ffffff", "#000000", 1920, 1080)
        sun = edit.new_light(level, "sun", empty, "e.png", 0)
        around = edit.new_light(level, "ambient", empty, "e.png", 0)
        self.assertEqual((sun["light"]["shadow"], "shadow" in around["light"]), (True, False))
        edit.set_param(level, sun["id"], "light", "shadow", False, 0)
        edit.set_param(level, sun["id"], "light", "darkness", 40.0, 0)
        self.assertEqual((sun["light"]["shadow"], sun["light"]["darkness"]), (False, 40.0))
        card = edit.new_primitive(level, "cube", empty, "e.png", 0)
        self.assertTrue(lights.shaded(card, "cast") and lights.shaded(card, "receive"))
        edit.set_param(level, card["id"], "shade", "cast", False, 0)
        self.assertEqual((lights.shaded(card, "cast"), lights.shaded(card, "receive")), (False, True))
        with self.assertRaises(edit.EditError):
            edit.set_param(level, sun["id"], "shade", "cast", False, 0)
        inspector = Inspector()
        inspector.scene_check = lambda c: True
        inspector.show_clip(card, 0, 30)
        self.assertEqual((inspector.widgets["shade_cast"].isChecked(), inspector.widgets["shade_receive"].isChecked()), (False, True))
        inspector.show_clip(sun, 0, 30)
        self.assertFalse(inspector.widgets["light_shadow"].isChecked())
        self.assertFalse(inspector.widgets[("light", "darkness")].isEnabled())
        self.assertNotIn("shade_cast", inspector.widgets)
        inspector.show_clip(around, 0, 30)
        self.assertNotIn("light_shadow", inspector.widgets)

    def test_text_presets_are_a_category_of_the_panel(self):
        from kiasecut import textpresets
        from kiasecut.ui.assets_panel import AssetsPanel
        from kiasecut.ui.timeline import MEDIA_MIME
        panel = AssetsPanel()
        got = []
        panel.addRequested.connect(got.append)
        lst = panel.lists["text"]
        self.assertEqual([lst.item(i).text() for i in range(lst.count())], [name for _k, name, _f in textpresets.PRESETS])
        md = lst.mimeData([lst.item(2)])
        self.assertEqual(bytes(md.data(MEDIA_MIME)).decode(), "text:black_outline")
        self.assertFalse(lst.item(2).icon().isNull())                                     # (a picture of its looks)
        lst.itemDoubleClicked.emit(lst.item(0))
        self.assertEqual(got, ["text:white"])

    def test_dropping_a_text_preset_adds_a_text_clip(self):
        import types
        from kiasecut.ui.main_window import MainWindow
        p = proj()
        made = []
        h = types.SimpleNamespace(ensure_project=lambda: True, apply=lambda _n, fn, select=None: made.append(fn(p)))
        MainWindow.place_asset(h, "text:black_box", "", 1_500_000)
        c = made[0]
        self.assertEqual((c["type"], c["start_us"], c["text"]["bg_on"], c["text"]["color"]), ("text", 1_500_000, True, [1.0, 1.0, 1.0]))
        MainWindow.place_asset(h, "text:nope", "", 0)                                     # (no such preset: nothing added)
        self.assertEqual(len(made), 1)

    def test_particles_are_a_category_of_the_panel(self):
        from kiasecut.ui.assets_panel import AssetsPanel
        from kiasecut.ui.timeline import MEDIA_MIME
        panel = AssetsPanel()
        got = []
        panel.addRequested.connect(got.append)
        lst = panel.lists["particle"]
        names = [a.name for a in assets.ASSETS if a.cat == "particle"]
        self.assertEqual([lst.item(i).text() for i in range(lst.count())], names)
        self.assertEqual(names[:3], ["粒子系統", "火花", "煙花彈"])
        self.assertEqual(bytes(lst.mimeData([lst.item(2)]).data(MEDIA_MIME)).decode(), "asset:particle.shells:#ffffff:#000000")
        for i in range(lst.count()):
            self.assertFalse(lst.item(i).icon().isNull())
        lst.itemDoubleClicked.emit(lst.item(0))
        self.assertEqual(got, ["asset:particle.system:#ffffff:#000000"])

    def test_a_particle_object_has_the_systems_settings_as_fields(self):
        from kiasecut import fx
        d = fx.get("builtin:particle_system")
        self.assertIsNone(d.error)
        a = assets.get("particle.magic")
        p = assets.make(a, "#ffffff", "#000000", 1920, 1080)
        self.assertEqual((p["family"], p["w"], p["h"]), ("particles", 1920, 1080))
        self.assertEqual((p["pt_emitter"], p["pt_count"], p["pt_look"]), ("圓形", 0, "星芒"))                  # (they start with none)
        self.assertAlmostEqual(p["pt_ewidth"], 360.0)                              # (written for 360 high: px of a 1080-high canvas)
        self.assertEqual(len(p["pt_colors_stops"]), 3)
        for par in d.params:                                                        # every parameter is a field, except the curve
            f = assets.pt_field(par)
            self.assertEqual(f is None, par.type == "curve", par.name)
            if f:
                self.assertIn(f, p, par.name)
                self.assertIn(f, assets.FIELD_INFO)
        q = assets.at(p, 0)
        self.assertIsInstance(q["pt_count"], int)
        self.assertFalse(assets.pt_enabled("pt_period", q))                         # 爆發間隔: only for a burst
        self.assertTrue(assets.pt_enabled("pt_ewidth", q))
        self.assertFalse(assets.pt_enabled("pt_threshold", q))
        e = assets.particle_effect(p)                                               # what the renderer runs
        self.assertEqual((e["filter"], e["params"]["emitter"], e["params"]["count"]), ("builtin:particle_system", "圓形", 0))
        self.assertNotIn("sprite_img", e["params"])
        self.assertNotIn("sources", e)
        p["pt_sprite_image"] = os.path.join(self.dir, "sprite.png")
        from PySide6.QtGui import QImage
        img = QImage(20, 10, QImage.Format_ARGB32)
        img.fill(0xff00ff00)
        img.save(p["pt_sprite_image"])
        src = assets.particle_effect(p)["sources"]["sprite_img"]
        self.assertEqual((src["kind"], src["img_w"], src["img_h"]), ("image", 20, 10))

    def test_a_particle_object_keeps_its_settings_keyframeable_and_runs_the_system(self):
        from kiasecut import project
        p = assets.make(assets.get("particle.magic"), "#ffffff", "#000000", 1920, 1080)
        p["pt_size"] = {"keys": [[0, 10.0, 0, 0, 0, 0], [1_000_000, 50.0, 0, 0, 0, 0]]}
        p = assets.normalize(p)
        self.assertAlmostEqual(assets.at(p, 500_000)["pt_size"], 30.0, delta=1.0)
        c = {"id": "c1", "type": "image", "asset": p, "effects": [], "start_us": 0, "duration_us": 1}
        effects = project.visual_effects(c)
        self.assertEqual([e["filter"] for e in effects], ["builtin:particle_system"])
        self.assertTrue(effects[0]["params"]["size"].get("keys"))                  # (the keyframes go to the filter as they are)

    def test_a_particle_object_is_never_a_still(self):
        from kiasecut import stillspans
        p = assets.make(assets.get("particle.magic"), "#ffffff", "#000000", 1920, 1080)
        c = {"id": "c1", "type": "image", "asset": p, "start_us": 0, "duration_us": 1, "media": {"path": "/a.svg"}}
        self.assertFalse(stillspans._own_still(c))
        c["asset"] = assets.make(assets.get("shape.rect"), "#ffffff", "#000000", 1920, 1080)
        self.assertTrue(stillspans._own_still(c))

    def test_inspector_groups_a_particle_objects_settings(self):
        from kiasecut.ui.inspector import Inspector
        p = proj()
        params = assets.make(assets.get("particle.magic"), "#ffffff", "#000000", 1920, 1080)
        edit.replace_media(p, "c1", assets.item(params, "/a.svg"), params)
        ins = Inspector()
        c = edit.find(p, "c1")[1]
        ins.show_clips([c], 0, 30)
        self.assertEqual(ins.widgets[("asset", "pt_count")].value(), 0)
        rows = ins._asset_rows
        self.assertTrue(ins._asset_form.isRowVisible(rows["pt_ewidth"]))
        self.assertFalse(ins._asset_form.isRowVisible(rows["pt_period"]))         # (only for a burst)
        self.assertFalse(ins._asset_form.isRowVisible(rows["pt_sub_life"]))       # (no sub-particles)
        self.assertIn(("key", "asset", "pt_size"), ins.widgets)                    # (every one has ◆)

    def test_inspector(self):
        from kiasecut.ui.inspector import Inspector
        p = proj()
        params = assets.make(assets.get("shape.star"), "#ff0000", "", 1920, 1080)
        edit.replace_media(p, "c1", assets.item(params, "/a.svg"), params)
        ins = Inspector()
        got, keys = [], []
        ins.paramEdited.connect(lambda ids, g, k, v: got.append((ids, g, k, v)))
        ins.keyToggled.connect(lambda ids, g, k: keys.append((g, k)))
        c = edit.find(p, "c1")[1]
        ins.show_clips([c], 0, 30)
        self.assertEqual(ins.widgets[("asset", "points")].value(), 5)
        self.assertEqual(ins.widgets[("asset", "color")].text(), "#ff0000")
        self.assertTrue(ins.widgets["scale_link"].isChecked())
        rows = ins._asset_rows
        self.assertFalse(ins._asset_form.isRowVisible(rows["fill_color2"]))       # (a plain colour: nothing more)
        self.assertFalse(ins._asset_form.isRowVisible(rows["fill_image"]))
        editor = ins.widgets[("asset", "fill_stops")]                  # the gradient bar: not shown for a colour
        self.assertFalse(ins._asset_form.isRowVisible(editor))
        editor.changed.emit([[0, [1, 0, 0, 1]], [0.3, [0, 1, 0, 1]], [1, [0, 0, 1, 1]]])
        ins._flush()
        self.assertEqual(got[-1][:3], (["c1"], "asset", "fill_stops"))
        self.assertEqual(len(got[-1][3]), 3)
        got.clear()
        ins.widgets[("asset", "w")].setValue(640)
        ins._flush()
        self.assertEqual(got, [(["c1"], "asset", "w", 640.0)])
        ins.widgets[("key", "asset", "points")].click()
        self.assertEqual(keys, [("asset", "points")])
        edit.toggle_key(p, "c1", "asset", "points", 0)
        ins.show_clips([c], 0, 30)
        self.assertEqual(ins.widgets[("key", "asset", "points")].property("key"), "on")
        ins.show_clips([edit.find(p, "c2")[1]], 0, 30)     # a plain picture: no asset section
        self.assertNotIn(("asset", "w"), ins.widgets)


class ScaleTests(unittest.TestCase):
    def tf(self, p, cid="c1"):
        return edit.find(p, cid)[1]["transform"]

    def test_linked_without_y(self):
        p = proj()
        edit.set_param(p, "c1", "transform", "scale", 2.0, 0)
        self.assertNotIn("scale_y", self.tf(p))           # Y follows X
        edit.set_param(p, "c1", "transform", "scale_y", 3.0, 0)
        self.assertEqual(self.tf(p)["scale"], 3.0)
        self.assertNotIn("scale_y", self.tf(p))

    def test_linked_keeps_ratio(self):
        p = proj()
        self.tf(p)["scale_y"] = 0.5
        edit.set_param(p, "c1", "transform", "scale", 2.0, 0)
        self.assertEqual((self.tf(p)["scale"], self.tf(p)["scale_y"]), (2.0, 1.0))
        edit.set_param(p, "c1", "transform", "scale_y", 3.0, 0)
        self.assertEqual((self.tf(p)["scale"], self.tf(p)["scale_y"]), (6.0, 3.0))

    def test_unlinked(self):
        p = proj()
        edit.set_param(p, "c1", "transform", "scale_link", False)
        edit.set_param(p, "c1", "transform", "scale", 2.0, 0)
        self.assertEqual((self.tf(p)["scale"], self.tf(p)["scale_y"]), (2.0, 1.0))
        edit.set_param(p, "c1", "transform", "scale_y", 0.25, 0)
        self.assertEqual((self.tf(p)["scale"], self.tf(p)["scale_y"]), (2.0, 0.25))
        edit.set_param(p, "c1", "transform", "scale_link", True)
        edit.set_param(p, "c1", "transform", "scale", 4.0, 0)
        self.assertEqual((self.tf(p)["scale"], self.tf(p)["scale_y"]), (4.0, 0.5))

    def test_keys(self):
        p = proj()
        self.tf(p)["scale_y"] = 0.5
        edit.toggle_key(p, "c1", "transform", "scale", S // 2)      # linked: both get a key
        self.assertTrue(curves.is_animated(self.tf(p)["scale"]))
        self.assertTrue(curves.is_animated(self.tf(p)["scale_y"]))
        edit.set_param(p, "c1", "transform", "scale", 2.0, S // 2)
        self.assertAlmostEqual(curves.value(self.tf(p)["scale_y"], S // 2), 1.0)
        edit.toggle_key(p, "c1", "transform", "scale_y", S // 2)    # and lose it together
        self.assertFalse(curves.is_animated(self.tf(p)["scale"]))
        self.assertFalse(curves.is_animated(self.tf(p)["scale_y"]))
        edit.set_param(p, "c1", "transform", "scale_link", False)
        edit.toggle_key(p, "c1", "transform", "scale", S // 2)      # unlinked: only X
        self.assertTrue(curves.is_animated(self.tf(p)["scale"]))
        self.assertFalse(curves.is_animated(self.tf(p)["scale_y"]))

    def test_live_values(self):
        h = {"scale": 2.0, "scale_y": 1.0}
        self.assertEqual(edit.with_linked_scale(h, {"scale": 4.0}, 0), {"scale": 4.0, "scale_y": 2.0})
        h["scale_link"] = False
        self.assertEqual(edit.with_linked_scale(h, {"scale": 4.0}, 0), {"scale": 4.0})
        self.assertEqual(edit.with_linked_scale({"scale": 2.0, "scale_link": False}, {"scale": 3.0}, 0),
                         {"scale": 3.0, "scale_y": 2.0})


class UnsavedProjectTests(unittest.TestCase):
    def test_shapes_drawn_outside_the_project_come_back_into_its_built_in_folder(self):
        from kiasecut import library
        d = tempfile.mkdtemp()
        try:
            cache, root = os.path.join(d, "cache"), os.path.join(d, "Project")
            os.makedirs(root)
            p = proj()
            a = assets.make(assets.get("shape.rect"), "#ff0000", "#000000", 192, 108)
            path = assets.store(os.path.join(cache, "media"), a)               # (a project with no folder yet)
            edit.replace_media(p, "c1", assets.item(a, path), a)
            plan = library.external_media(p, root)
            self.assertIn(path, plan)
            self.assertIn("/Media/" + assets.FOLDER + "/", plan[path])         # (not 匯入的素材)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class PanelDragTests(unittest.TestCase):
    def test_shapes_can_be_dragged_in_the_grid_and_in_the_list(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QAbstractItemView
        from kiasecut.ui import viewmode
        from kiasecut.ui.assets_panel import AssetsPanel
        was = viewmode.remembered("assets", "grid")
        try:
            for mode in ("grid", "list", "grid"):
                viewmode.remember("assets", mode)
                panel = AssetsPanel()
                for lst in panel.lists.values():
                    self.assertTrue(lst.dragEnabled(), mode)
                    self.assertEqual(lst.dragDropMode(), QAbstractItemView.DragOnly)
                panel.view_row.itemAt(panel.view_row.count() - 1).widget().click()      # (the other view)
                for lst in panel.lists.values():
                    self.assertTrue(lst.dragEnabled(), mode)
                md = panel.lists["shape"].mimeData([panel.lists["shape"].item(0)])
                self.assertTrue(bytes(md.data("application/x-kiasecut-media")).startswith(b"asset:") or md.formats())
        finally:
            viewmode.remember("assets", was)


class PaintTests(unittest.TestCase):
    """A shape's fill and outline can be a gradient or a picture, not only a colour."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        from PySide6.QtGui import QColor, QImage
        im = QImage(8, 8, QImage.Format_ARGB32)
        im.fill(QColor("#00ff00"))
        self.pic = os.path.join(self.dir, "green.png")
        im.save(self.pic)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def shape(self, **fields):
        p = assets.make(assets.get("shape.rect"), "#ff0000", "#0000ff", 1920, 1080)
        p.update(w=200, h=100)
        return assets.at(changed(p, **fields), 0)

    def render(self, q, w=200):
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QColor, QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
        text = assets.svg(q)
        r = QSvgRenderer(QByteArray(text.encode("utf-8")))
        self.assertTrue(r.isValid())
        im = QImage(w + 2 * int(assets.overflow(q)), 100 + 2 * int(assets.overflow(q)), QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor(0, 0, 0, 0))
        pt = QPainter(im)
        r.render(pt)
        pt.end()
        return im

    def test_gradient_fill(self):
        im = self.render(self.shape(fill_type="gradient", color="#ff0000", fill_color2="#0000ff", fill_angle=0))
        self.assertGreater(im.pixelColor(10, 50).red(), 200)
        self.assertGreater(im.pixelColor(190, 50).blue(), 200)

    def test_picture_fill_and_outline(self):
        q = self.shape(fill_type="image", fill_image=self.pic, stroke_on=True, stroke=20, stroke_type="gradient",
                       stroke_color="#ffffff", stroke_color2="#000000", stroke_angle=90)
        im = self.render(q)
        c = im.pixelColor(100, 50)
        self.assertEqual((c.red(), c.green(), c.blue()), (0, 255, 0))           # the picture inside
        self.assertGreater(im.pixelColor(100, 2).red(), 150)                     # the outline's white top
        self.assertLess(im.pixelColor(100, 97).red(), 100)                       # ... fading to black

    def test_picture_outline_and_missing_file(self):
        im = self.render(self.shape(stroke_on=True, stroke=20, stroke_type="image", stroke_image=self.pic))
        self.assertEqual(im.pixelColor(100, 3).green(), 255)
        self.assertEqual(im.pixelColor(100, 50).red(), 255)                      # the fill is still red
        q = self.shape(fill_type="image", fill_image=os.path.join(self.dir, "none.png"))
        self.assertEqual(self.render(q).pixelColor(100, 50).red(), 255)          # unreadable: the colour

    def test_blender_texture_fill_and_outline(self):
        from kiasecut import textures
        for kind in textures.KINDS:
            q = self.shape(fill_type=kind, fill_color2="#ffffff", color="#000000", stroke_on=True, stroke=20,
                           stroke_type=kind, stroke_scale=3)
            im = self.render(q)
            self.assertGreater(im.pixelColor(100, 50).alpha(), 250, kind)
            self.assertGreater(im.pixelColor(100, 3).alpha(), 250, kind)
        q = self.shape(fill_type="checker", color="#000000", fill_color2="#ffffff")
        im = self.render(q)
        self.assertGreater(len({im.pixelColor(x, 50).red() for x in range(0, 200, 5)}), 1)    # not one colour

    def test_gradient_with_several_stops(self):
        stops = [[0, [1, 0, 0, 1]], [0.5, [0, 1, 0, 1]], [1, [0, 0, 1, 1]]]
        im = self.render(self.shape(fill_type="gradient", fill_stops=stops))
        self.assertGreater(im.pixelColor(2, 50).red(), 200)
        self.assertGreater(im.pixelColor(100, 50).green(), 200)       # the middle stop
        self.assertGreater(im.pixelColor(197, 50).blue(), 200)
        g = changed(assets.make(assets.get("gradient.custom.0"), "#ff0000", "#0000ff", 200, 100), stops=stops)
        self.assertEqual(len(assets.at(g, 0)["stops"]), 3)
        self.assertIn('offset="0.5"', assets.svg(assets.at(g, 0)))
        self.assertEqual(assets.clean("stops", [[0, [1, 1, 1, 1]]]), [])      # (one stop: none of its own)
        self.assertEqual(len(assets.stops_of(assets.at(g, 0))), 3)
        self.assertEqual(len(assets.stops_of(assets.at(assets.make(assets.get("gradient.0"), "", "", 20, 10), 0))), 2)

    def test_stops_and_curve_keys_go_through_set_param(self):
        p = proj()
        params = assets.make(assets.get("shape.rect"), "#ff0000", "#0000ff", 1920, 1080)
        edit.replace_media(p, "c1", assets.item(params, "/a.svg"), params)
        stops = [[0, [1, 0, 0, 1]], [0.5, [0, 1, 0, 0.5]], [1, [0, 0, 1, 1]]]
        edit.set_param(p, "c1", "asset", "fill_stops", stops)
        self.assertEqual(len(edit.find(p, "c1")[1]["asset"]["fill_stops"]), 3)
        e = edit.put_effect(p, "c1", "builtin:duotone")
        keys = [[0, 0, 0, 0, 0.3, 0], [1, 1, -0.3, 0, 0, 0]]
        edit.set_param(p, "c1", "fx:" + e["id"], "ease", keys)
        self.assertEqual(edit.find(p, "c1")[1]["effects"][0]["params"]["ease"], keys)

    def test_the_editor_is_not_pulled_back_while_it_is_used(self):
        from kiasecut.ui.gradientbar import GradientEditor
        ed = GradientEditor()
        self.addCleanup(shiboken6.delete, ed)                         # (a widget left to the end of the process is deleted after the application: a crash then)
        ed.set_stops([[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]])
        ed.bar.sel = 1
        ed.set_stops([[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]])          # (the same: nothing is reset)
        self.assertEqual(ed.bar.sel, 1)
        ed.bar.dragging = True
        ed.bar.stops[1][0] = 0.6
        ed.set_stops([[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]])          # (a refresh with the old value, mid-drag)
        self.assertEqual(ed.bar.stops[1][0], 0.6)

    def test_old_parameters_still_load(self):
        p = changed(assets.make(assets.get("shape.star"), "#fff", "#000", 1920, 1080))
        self.assertEqual(p["fill_type"], "solid")
        self.assertEqual(assets.normalize({k: v for k, v in p.items() if "type" not in k})["stroke_type"], "solid")


class VisualizerAssetTests(unittest.TestCase):
    def test_the_four_visualizers_are_in_the_tab(self):
        from kiasecut import viz
        from kiasecut.ui.assets_panel import AssetsPanel
        panel = AssetsPanel()
        lst = panel.lists["viz"]
        self.assertEqual([lst.item(i).text() for i in range(lst.count())], list(viz.KINDS.values()))
        self.assertTrue(lst.dragEnabled())
        self.assertFalse(lst.item(0).icon().isNull())
        got = []
        panel.addRequested.connect(got.append)
        lst.itemDoubleClicked.emit(lst.item(2))
        self.assertEqual(got, ["viz:scope"])
        md = lst.mimeData([lst.item(1)])
        self.assertEqual(bytes(md.data("application/x-kiasecut-media")).decode(), "viz:wave")
        panel.refresh()                                             # (the colours of the panel do not touch them)


class TestPictureTests(unittest.TestCase):
    """內建素材 > 測試用圖片: the hand drawn pictures."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_every_picture_is_there_and_draws(self):
        for name in assets.TEST_PICTURES:
            it = assets.test_item(self.dir, name)
            self.assertEqual(os.path.basename(os.path.dirname(it["path"])), assets.FOLDER)
            im = QImage(it["path"])
            self.assertEqual((im.width(), im.height()), assets.TEST_SIZE, name)

    def test_a_copy_that_was_lost_is_made_again(self):
        p = proj()
        c = library.place_item(p, assets.test_item(self.dir, "example-filter"), None, 0)
        was = c["media"]["path"]
        os.remove(was)
        self.assertEqual(assets.restore([c], self.dir + "/other"), [(was, c["media"]["path"])])
        self.assertTrue(os.path.exists(c["media"]["path"]))

    def test_the_folder_may_be_deleted(self):
        p = proj()
        pic = assets.test_item(self.dir, "example-filter")["path"]
        c = library.place_item(p, assets.test_item(self.dir, "example-wiki-mask"), None, 0)
        c["mask"] = {"image": pic}
        c["effects"] = [{"filter": "builtin:x", "sources": {"a": {"image": pic}}}]
        viz = {"id": "v", "type": "image", "viz": {}, "start_us": 0, "duration_us": 1,
               "media": {"path": assets.viz_file(self.dir)}}
        p["tracks"][0]["clips"].append(viz)
        shutil.rmtree(os.path.join(self.dir, assets.FOLDER))
        moved = assets.restore_project(p, self.dir)
        self.assertEqual(len(moved), 3)
        for path in (c["media"]["path"], c["mask"]["image"], c["effects"][0]["sources"]["a"]["image"], viz["media"]["path"]):
            self.assertTrue(os.path.exists(path), path)
        self.assertEqual(QImage(viz["media"]["path"]).pixelColor(0, 0).alpha(), 0)

    def test_models_leave_the_folder(self):
        old = os.path.join(self.dir, assets.FOLDER, "models", "m.kmodel").replace("\\", "/")
        os.makedirs(os.path.dirname(old))
        with open(old, "wb") as fh:
            fh.write(b"model")
        p = proj()
        c = library.place_item(p, assets.test_item(self.dir, "example-filter"), None, 0)
        c["solid"] = {"model": old}
        assets.move_models(p, self.dir)
        new = c["solid"]["model"]
        self.assertIn("/" + assets.MODEL_FOLDER + "/", new)
        shutil.rmtree(os.path.join(self.dir, assets.FOLDER))
        self.assertTrue(os.path.exists(new))
        c["solid"]["model"] = old                       # (a project never saved since)
        assets.restore_project(p, self.dir)
        self.assertEqual(c["solid"]["model"], new)


if __name__ == "__main__":
    unittest.main()
