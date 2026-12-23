"""KiaseDesign's 輸出 (vectorout.py, rasterdialog.py): SVG and PDF stay vectors - shapes as their own SVG, texts and boolean
groups as outlines, groups and component instances gone into - and look as the canvas draws them; a layer that cannot (an
effect, a mask...) is a picture at the dpi asked for, told first (a group with one inside: the whole group); 1·2·3x makes
the @1x / @2x / @3x rows."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, fx, project, render  # noqa: E402
from kiasedesign import document, shots, vectorout  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if project.clip_name(c) == name)


def svg_picture(path, size):
    img = QImage(size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    QSvgRenderer(path).render(p)
    p.end()
    return img


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-export-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.root, self.kid = document.demo()
        self.level = self.root["compounds"][self.kid]

    def test_vectors_where_it_can_and_a_group_with_an_effect_as_a_picture(self):
        pl = vectorout.plan(self.root, self.level, fill=QColor("#ffffff"))
        kinds = [i[0] for i in pl.items]
        self.assertEqual(kinds.count("svg"), 3)                              # (background, rectangle, ellipse)
        self.assertEqual(kinds.count("path"), 2)                             # (the boolean group, the text)
        self.assertEqual(kinds.count("image"), 1)                            # (the group: its star has a node effect)
        self.assertEqual([(r[1], r[3]) for r in pl.rasters], [("Group", "group")])

    def test_the_svg_looks_as_the_canvas_draws_it(self):
        pl = vectorout.plan(self.root, self.level, fill=QColor(self.level.get("design_fill", "#ffffff")))
        path = os.path.join(self.dir, "a.svg")
        vectorout.write_svg(path, pl)
        ref = document.picture(self.root, self.kid)
        got = svg_picture(path, ref.size())
        a, b = render.image_to_array(ref).astype(int), render.image_to_array(got).astype(int)
        far = (abs(a - b).max(axis=2) > 40).mean()
        self.assertLess(far, 0.01)                                           # (anti-aliased edges differ, little else)

    def test_a_pdf_page_as_big_as_the_artboard(self):
        pl = vectorout.plan(self.root, self.level, fill=QColor("#ffffff"))
        path = os.path.join(self.dir, "a.pdf")
        vectorout.write_pdf(path, pl)
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"%PDF"))
        w, h = self.level["width"] * 0.75, self.level["height"] * 0.75
        import re
        box = [float(x) for x in re.search(rb"/MediaBox \[([^\]]*)\]", data).group(1).split()]
        self.assertEqual(box, [0.0, 0.0, w, h])

    def test_a_component_instance_is_gone_into(self):
        lvl = self.level
        edit.ROOTS.append(self.root)
        try:
            document.make_component(self.root, self.kid, [named(lvl, "Rectangle")["id"], named(lvl, "Ellipse")["id"]])
        finally:
            edit.ROOTS.pop()
        project.link(self.root)
        pl = vectorout.plan(self.root, lvl)
        self.assertEqual([i[0] for i in pl.items].count("svg"), 3)
        self.assertEqual([r[1] for r in pl.rasters], ["Group"])


    def test_what_svg_cannot_show_as_it_is_drawn_becomes_a_picture(self):
        lvl = self.level
        edit.ROOTS.append(self.root)
        try:
            g = edit.make_group(self.root, lvl, [named(lvl, "Rectangle")["id"], named(lvl, "Ellipse")["id"]])
            edit.set_param(lvl, g["id"], "transform", "opacity", 0.5)
            t = named(lvl, "Title")
            edit.set_text(lvl, t["id"], underline=True)
        finally:
            edit.ROOTS.pop()
        project.link(self.root)
        why = {r[1]: r[2] for r in vectorout.plan(self.root, lvl, draw=False).rasters}
        self.assertEqual(why[project.clip_name(g)], "群組透明度")        # (the two would show through each other)
        self.assertEqual(why["Title"], "文字效果")                       # (底線: not in the outlines)
        edit.set_param(lvl, g["id"], "transform", "opacity", 1.0)
        edit.set_group_matte(lvl, g["id"], on=True)
        why = {r[1]: r[2] for r in vectorout.plan(self.root, lvl, draw=False).rasters}
        self.assertEqual(why[project.clip_name(g)], "遮罩")

    def same(self, far=0.01):
        """The SVG of the level looks as the renderer draws it; {name: why} of what is a picture in it."""
        lvl = self.level
        project.link(self.root)
        pl = vectorout.plan(self.root, lvl)
        path = os.path.join(self.dir, "s.svg")
        vectorout.write_svg(path, pl)
        view = {"width": lvl["width"], "height": lvl["height"], "fps": 30, "duration_us": 1, "compounds": self.root["compounds"], "tracks": lvl["tracks"]}
        ref = render.Renderer().render(view, 0, lvl["width"], lvl["height"], alpha=True)
        a, b = (render.image_to_array(i).astype(int) for i in (ref, svg_picture(path, ref.size())))
        self.assertLess((abs(a - b).max(axis=2) > 40).mean(), far)
        return {r[1]: r[2] for r in pl.rasters}

    def test_a_masked_layer_is_cut_in_the_file_too(self):
        lvl = self.level
        rect, ell = named(lvl, "Rectangle"), named(lvl, "Ellipse")
        rect["mask"] = dict(kind="circle", invert=False, cx=0.0, cy=0.0, w=.5, h=.5, rotation=0.0, feather=0.0)
        self.assertEqual(self.same().get("Rectangle"), "遮罩")
        rect["mask"]["enabled"] = False                                      # (off: it cuts nothing, and the layer stays a vector)
        self.assertNotIn("Rectangle", self.same())
        rect.pop("mask")
        rect["transform"].update(x=ell["transform"]["x"], y=ell["transform"]["y"])
        edit.mask_by_shape(lvl, ell["id"], [rect["id"]], (lvl["width"], lvl["height"]))         # (cut by another layer of it)
        self.assertEqual(self.same().get("Rectangle"), "遮罩")

    def test_a_shadow_is_there_and_as_big_as_it_is(self):
        rect = named(self.level, "Rectangle")
        rect["transform"].update(shadow_on=True, shadow_x=30, shadow_y=30, shadow_blur=4, shadow_opacity=1.0)
        self.assertEqual(self.same(far=0.004).get("Rectangle"), "陰影")

    def test_an_effect_switched_off_does_not_make_a_picture(self):
        rect = named(self.level, "Rectangle")
        rect["effects"] = [dict(fx.new_effect("builtin:invert", "e1"), disabled=True)]
        self.assertNotIn("Rectangle", self.same())

    def test_a_picture_in_it_is_never_huge(self):
        pl = vectorout.plan(self.root, self.level, dpi=20000)            # (the group with an effect: a picture)
        img = next(i[1] for i in pl.items if i[0] == "image")
        self.assertLessEqual(img.width() * img.height(), vectorout.PICTURE_PX)


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-export-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.w = DesignWindow(*document.demo())
        self.w.ask_rasters = lambda rasters: 96                          # (no dialog no one answers)
        self.w.warn = lambda text, detail="": None
        self.w.resize(1400, 900)
        self.w.show()
        shots.settle(5)
        self.addCleanup(lambda: (self.w.shutdown(), self.w.close(), self.w.deleteLater(), shots.settle()))

    def test_svg_and_pdf_ask_first_and_write(self):
        asked = []
        self.w.ask_rasters = lambda rasters: asked.append(rasters) or None
        rows = [{"scale": 1.0, "suffix": "", "format": "SVG"}, {"scale": 1.0, "suffix": "", "format": "PDF"}]
        self.assertEqual(self.w.export_files(self.dir, rows), [])            # (said no: nothing written)
        self.assertEqual(len(asked), 1)
        self.w.ask_rasters = lambda rasters: 96
        done = self.w.export_files(self.dir, rows)
        self.assertEqual(sorted(os.path.splitext(p)[1] for p in done), [".pdf", ".svg"])
        self.assertTrue(all(os.path.getsize(p) > 0 for p in done))

    def test_a_layer_alone_as_svg_is_cut_to_it(self):
        s = self.w.session
        rect = named(s.level(), "Rectangle")
        s.select({rect["id"]}, rect["id"])
        done = self.w.export_files(self.dir, [{"scale": 1.0, "suffix": "", "format": "SVG"}])
        with open(done[0], encoding="utf-8") as fh:
            head = fh.read(400)
        self.assertIn('width="300"', head)
        self.assertIn('height="180"', head)

    def test_a_layer_in_a_moved_group_is_exported_where_it_is(self):
        s, w = self.w.session, self.w
        lvl = s.level()
        rect, ell = named(lvl, "Rectangle"), named(lvl, "Ellipse")
        g = s.apply("g", lambda l: edit.make_group(s.root, l, [rect["id"], ell["id"]]))
        s.apply("m", lambda l: edit.set_param(l, g["id"], "transform", "x", g["transform"].get("x", 0) + 0.2))
        rect = named(s.level(), "Rectangle")
        s.select({rect["id"]}, rect["id"])
        done = w.export_files(self.dir, [{"scale": 1.0, "suffix": "", "format": "SVG"},
                                         {"scale": 1.0, "suffix": "", "format": "PNG"}])
        self.assertEqual(len(done), 2)
        pl, _crop = w._vector_plan(rect, None, 96)
        self.assertEqual([i[0] for i in pl.items], ["svg"])               # (the rectangle: not nothing)
        png = QImage(next(p for p in done if p.endswith(".png")))
        self.assertEqual((png.width(), png.height()), (300, 180))
        self.assertEqual(png.pixelColor(png.width() // 2, png.height() // 2).name(), "#3d7bd9")   # (all of it there)

    def test_a_layer_alone_keeps_the_mask_another_layer_gives_it(self):
        s, w = self.w.session, self.w
        lvl = s.level()
        rect, ell = named(lvl, "Rectangle"), named(lvl, "Ellipse")
        s.apply("m", lambda l: [edit.find(l, rect["id"])[1]["transform"].update(x=ell["transform"]["x"], y=ell["transform"]["y"]),
                                edit.mask_by_shape(l, ell["id"], [rect["id"]], (l["width"], l["height"]))])
        rect = named(s.level(), "Rectangle")
        s.select({rect["id"]}, rect["id"])
        done = w.export_files(self.dir, [{"scale": 1.0, "suffix": "", "format": "PNG"}, {"scale": 1.0, "suffix": "", "format": "SVG"}])
        for path in done:
            pic = QImage(path) if path.endswith(".png") else svg_picture(path, QSvgRenderer(path).defaultSize())
            self.assertEqual(pic.pixelColor(pic.width() // 2, pic.height() // 2).name(), "#3d7bd9", path)      # (it is there)
            self.assertEqual(pic.pixelColor(2, 2).alpha(), 0, path)                                            # (and cut)

    def test_names_files_cannot_have_two_of_a_name_and_files_there(self):
        s, w = self.w.session, self.w
        rect = named(s.level(), "Rectangle")
        s.apply("n", lambda l: edit.rename_clip(l, rect["id"], 'Icon/Home:"1"'))
        s.select({rect["id"]}, rect["id"])
        rows = [{"scale": 1.0, "suffix": "", "format": "SVG"}, {"scale": 1.0, "suffix": "", "format": "SVG"}]
        asked = []
        w.ask_overwrite = lambda paths: asked.append(paths) or False
        done = w.export_files(self.dir, rows)
        self.assertEqual(sorted(os.path.basename(p) for p in done), ["Icon_Home__1_-2.svg", "Icon_Home__1_.svg"])
        self.assertEqual(asked, [])
        self.assertEqual(w.export_files(self.dir, rows), [])             # (there already: asked, said no)
        self.assertEqual(len(asked[0]), 2)
        w.ask_overwrite = lambda paths: True
        self.assertEqual(len(w.export_files(self.dir, rows)), 2)

    def test_what_cannot_be_written_is_told_and_the_rest_written(self):
        s, w = self.w.session, self.w
        failed = []
        rows = [{"scale": 1.0, "suffix": "", "format": "PNG"}, {"scale": 200.0, "suffix": "@big", "format": "PNG"}]
        done = w.export_files(self.dir, rows, failed=failed)
        self.assertEqual(len(done), 1)
        self.assertEqual([why for _n, why in failed], ["太大"])
        ro = os.path.join(self.dir, "ro")
        os.makedirs(ro)
        os.chmod(ro, 0o500)
        self.addCleanup(os.chmod, ro, 0o700)
        if os.access(ro, os.W_OK):
            self.skipTest("this user writes into read-only folders")
        failed.clear()
        self.assertEqual(w.export_files(ro, [{"scale": 1.0, "suffix": "", "format": "SVG"},
                                             {"scale": 1.0, "suffix": "", "format": "PDF"},
                                             {"scale": 1.0, "suffix": "", "format": "PNG"}], failed=failed), [])
        self.assertEqual(len(failed), 3)
        self.assertEqual(os.listdir(ro), [])                             # (no half files)

    def test_slices_make_the_three_rows(self):
        d = self.w.design
        d.tabs.setCurrentIndex(1)
        shots.settle()
        d.slices()
        self.assertEqual([(r["scale"], r["suffix"]) for r in d.export_rows], [(1.0, ""), (2.0, "@2x"), (3.0, "@3x")])


if __name__ == "__main__":
    unittest.main()
