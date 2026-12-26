"""Lunacy designs (.free) as 靜態元件, and the 剪映 import swapping the pictures exported from them."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import gpu, project, renderexport  # noqa: E402
from kiasecut.importers import jianying, lunacy  # noqa: E402

APP = QApplication.instance() or QApplication([])

SQUARE = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]


def design():
    """Three frames: a red board with a white box, a letter O (a square with a square hole) in a group turned 90°, and one
    whose content is masked (an SVG)."""
    box = {"_t": "RECT", "id": "r", "name": "Box", "transform": [50, 25], "size": [100, 50], "fills": [{"color": "F"}]}
    letter = {"_t": "SHAPE", "id": "s", "name": "O", "size": [60, 60], "fills": [{"colorId": "v"}], "layers": [
        {"_t": "PATH", "id": "p1", "size": [60, 60], "points": SQUARE},
        {"_t": "PATH", "id": "p2", "transform": [20, 20], "size": [20, 20], "points": SQUARE}]}
    text = {"_t": "TEXT", "id": "t", "transform": [10, 70], "size": [180, 20], "text": "Hi",
            "textStyle": {"font": "NoSuchFont-Bold", "size": 16, "color": "0", "align": 2}}
    masked = {"_t": "GROUP", "id": "g2", "size": [200, 100], "layers": [
        {"_t": "RECT", "id": "m", "mask": True, "size": [100, 100], "fills": [{"color": "F"}]},
        {"_t": "RECT", "id": "r2", "size": [200, 100], "fills": [{"color": "00F"}]}]}
    page = {"id": "pg", "layers": [
        {"_t": "FRAME", "id": "f1", "name": "Board", "size": [200, 100], "fills": [{"color": "F00"}], "layers": [box]},
        {"_t": "FRAME", "id": "f2", "name": "Letter", "size": [200, 100], "fills": [{"color": "0000"}], "layers": [
            {"_t": "GROUP", "id": "g", "transform": [0, -1, 130, 1, 0, 20], "size": [60, 60], "layers": [letter]}, text]},
        {"_t": "FRAME", "id": "f3", "name": "Masked", "size": [200, 100], "layers": [masked]}]}
    return {"document.json": {"id": "d", "pages": ["pg"], "colorVariables": [{"id": "v", "value": "4CAF50"}]},
            "meta.json": {"app": "lunacy"}, "pages/pg.json": page}


def write(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, json.dumps(data))


def layers(root, kid):
    return [t["clips"][0] for t in root["compounds"][kid]["tracks"]]


class LunacyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, "Design.free")
        write(self.file, design())
        self.media = os.path.join(self.dir, "Media")
        self.was = gpu.enabled
        gpu.enabled = False
        self.addCleanup(setattr, gpu, "enabled", self.was)

    def test_colours(self):
        self.assertEqual(lunacy.rgba("F"), [1, 1, 1, 1])
        self.assertEqual(lunacy.rgba("1C")[:3], [0x1c / 255] * 3)
        self.assertEqual(lunacy.rgba("F00"), [1, 0, 0, 1])
        self.assertEqual(lunacy.rgba("0000"), [0, 0, 0, 0])
        self.assertEqual(lunacy.rgba("FF4D4D")[:3], [1, 0x4d / 255, 0x4d / 255])
        self.assertEqual(lunacy.rgba("80FF0000"), [1, 0, 0, 128 / 255])       # (alpha first, as Lunacy writes it)
        self.assertEqual(lunacy.rgba("7FFFFFFF"), [1, 1, 1, 127 / 255])
        self.assertEqual(lunacy.rgba("6000"), [0, 0, 0, 0x66 / 255])

    def test_frames_become_static_components(self):
        root = project.new(1920, 1080, 30.0)
        ids, warnings = lunacy.import_file(root, self.file, self.media)
        self.assertEqual((len(ids), warnings), (3, []))
        comp = root["compounds"][ids[0]]
        self.assertEqual((comp["name"], comp["static"], comp["component"], comp["width"], comp["height"]),
                         ("Board", True, True, 200, 100))
        bg, box = layers(root, ids[0])
        self.assertEqual((bg["asset"]["family"], bg["asset"]["color"]), ("solid", [1.0, 0.0, 0.0, 1.0]))
        self.assertEqual((box["asset"]["family"], box["asset"]["w"], box["asset"]["h"]), ("rect", 100, 50))
        self.assertEqual((box["transform"]["x"], box["transform"]["y"]), (0.0, 0.0))       # (its middle on the frame's)
        self.assertTrue(os.path.isfile(box["media"]["path"]))                                # (drawn into .內建素材)
        # importing it again uses the same components
        self.assertEqual(lunacy.import_file(root, self.file, self.media)[0], ids)

    def test_shape_turned_group_and_text(self):
        root = project.new(1920, 1080, 30.0)
        ids, _ = lunacy.import_file(root, self.file, self.media)
        group, text = layers(root, ids[1])                   # (a see-through frame: no background)
        self.assertEqual((group["type"], group.get("blend")), ("group", "pass_through"))   # (Lunacy's group kept, 穿透 as there)
        (shape,) = [t["clips"][0] for t in group["tracks"]]
        p = shape["asset"]
        self.assertEqual((p["family"], len(p["paths"]), p["color"][:3]), ("path", 2, [0x4c / 255, 0xaf / 255, 0x50 / 255]))
        # the group's turn moved the letter to x 70 - 130, y 20 - 80: its middle at (100, 50), the frame's own
        self.assertAlmostEqual(shape["transform"]["x"], 0.0)
        self.assertAlmostEqual(shape["transform"]["y"], 0.0)
        self.assertEqual((round(p["w"]), round(p["h"])), (60, 60))
        tx = text["text"]
        self.assertEqual((tx["content"], tx["align"], tx["font_path"]), ("Hi", "center", "NoSuchFont-Bold.ttf"))
        self.assertAlmostEqual(tx["size"] * 11.13 * 100 / 1080, 16, places=3)               # 16 px on a 100-high canvas
        self.assertAlmostEqual(text["transform"]["y"], -0.6)                                 # (y 70 - 90: middle 80)

    def test_mask_is_a_group(self):
        """A Lunacy mask: a group clip whose 遮罩 is the mask's shape (opaque, not shown), the mask's own fill drawn under it."""
        root = project.new(200, 100, 30.0)
        ids, _ = lunacy.import_file(root, self.file, self.media)
        (outer,) = layers(root, ids[2])                      # (the group the mask is in, kept)
        shown, group = [t["clips"][0] for t in outer["tracks"]]
        self.assertEqual((shown["asset"]["family"], shown["asset"]["color"]), ("rect", [1, 1, 1, 1]))
        self.assertEqual((group["type"], group["matte"]["on"], group["matte"]["show"]), ("group", True, False))
        mask, blue = [t["clips"][0] for t in group["tracks"]]
        self.assertEqual((mask["asset"]["color"][3], blue["asset"]["color"]), (1.0, [0, 0, 1, 1]))
        view, t = renderexport.static_view(root, root["compounds"][ids[2]])
        out = os.path.join(self.dir, "masked.png")
        renderexport.still(view, t, (200, 100), out)
        with Image.open(out) as im:
            im = im.convert("RGBA")
            self.assertEqual(im.getpixel((50, 50))[:3], (0, 0, 255))
            self.assertLess(im.getpixel((150, 50))[3], 10)                  # (cut off by the mask)

    def test_what_kiasecut_cannot_draw_is_an_svg(self):
        odd = {"_t": "RECT", "id": "b", "size": [100, 100], "blendMode": 12, "fill": "F00"}      # (色相: no such blend here)
        page = {"id": "pg", "layers": [{"_t": "FRAME", "id": "f", "name": "Odd", "size": [100, 100], "layers": [odd]}]}
        path = os.path.join(self.dir, "Odd.free")
        write(path, {"document.json": {"id": "d", "pages": ["pg"]}, "meta.json": {}, "pages/pg.json": page})
        root = project.new(100, 100, 30.0)
        ids, _ = lunacy.import_file(root, path, self.media)
        (pic,) = layers(root, ids[0])
        self.assertEqual(os.path.dirname(pic["media"]["path"]), self.media.replace("\\", "/") + "/" + lunacy.SVG_FOLDER)
        with self.assertRaises(lunacy.Unsupported):                           # (without a folder for the SVG)
            lunacy.add_component(project.new(100, 100, 30.0), lunacy.read(path), lunacy.read(path)["frames"][0])

    def test_big_frames_are_scaled_to_the_canvas(self):
        root = project.new(100, 100, 30.0)
        ids, _ = lunacy.import_file(root, self.file, self.media)
        comp = root["compounds"][ids[0]]
        self.assertEqual((comp["width"], comp["height"]), (100, 50))
        self.assertEqual(layers(root, ids[0])[1]["asset"]["w"], 50)

    def test_drawn_as_designed(self):
        root = project.new(200, 100, 30.0)
        ids, _ = lunacy.import_file(root, self.file, self.media)
        view, t = renderexport.static_view(root, root["compounds"][ids[0]])
        out = os.path.join(self.dir, "board.png")
        renderexport.still(view, t, (200, 100), out)
        with Image.open(out) as im:
            im = im.convert("RGB")
            self.assertEqual(im.getpixel((10, 10)), (255, 0, 0))
            self.assertEqual(im.getpixel((100, 50)), (255, 255, 255))

    def test_pictures_exported_from_frames_are_swapped(self):
        folder = os.path.join(self.dir, "src")
        os.makedirs(folder)
        shutil.move(self.file, os.path.join(folder, "Design.free"))
        for name, size in (("Board@2x.png", (400, 200)), ("Letter.png", (300, 300)), ("Other.png", (200, 100))):
            Image.new("RGB", size).save(os.path.join(folder, name))
        root = project.new(1920, 1080, 30.0)
        clips = [{"id": f"c{i}", "type": "image", "name": n, "start_us": i * 1_000_000, "duration_us": 1_000_000,
                  "source_start_us": 0, "media": {"path": os.path.join(folder, n).replace("\\", "/"), "width": w, "height": h},
                  "transform": {"x": 0.5, "y": 0.0, "scale": 2.0, "rotation": 0.0, "opacity": 1.0}}
                 for i, (n, (w, h)) in enumerate((("Board@2x.png", (400, 200)), ("Letter.png", (300, 300)),
                                                  ("Other.png", (200, 100))))]
        root["tracks"] = project.timeline(root)["tracks"] = [{"id": "t0", "kind": "video", "name": "V", "clips": clips}]
        n, warnings = lunacy.swap_pictures(root, self.media, [folder])
        self.assertEqual((n, warnings), (1, []))                 # (Letter is not the frame's shape; Other is no frame)
        board, letter, other = clips
        self.assertEqual((board["type"], board["compound"]["name"], board["transform"]["scale"]), ("compound", "Board", 2.0))
        self.assertNotIn("media", board)
        self.assertEqual((letter["type"], other["type"]), ("image", "image"))

    def test_jianying_roots(self):
        drafts = os.path.join(self.dir, "Drafts")
        os.makedirs(os.path.join(drafts, "mine"))
        os.makedirs(os.path.join(drafts, ".SRC"))
        self.assertEqual(jianying.lunacy_roots(os.path.join(drafts, "mine")),
                         [os.path.join(drafts, "mine"), os.path.join(drafts, ".SRC")])


K = 0.5523                                                    # (a quarter circle's handles, of its radius)
CIRCLE = [[0.5, 0, 3, 0, 0.5 + K / 2, 0, 0.5 - K / 2, 0], [1, 0.5, 3, 0, 1, 0.5 + K / 2, 1, 0.5 - K / 2],
          [0.5, 1, 3, 0, 0.5 - K / 2, 1, 0.5 + K / 2, 1], [0, 0.5, 3, 0, 0, 0.5 - K / 2, 0, 0.5 + K / 2]]


class CurveTest(unittest.TestCase):
    """Curved paths (Bézier handles), corner radii, open lines and the short way of writing a fill / border."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.was = gpu.enabled
        gpu.enabled = False
        self.addCleanup(setattr, gpu, "enabled", self.was)

    def test_points(self):
        # [x, y, mode, radius, out x, out y (, in x, in y)]: fractions of the size, where the handles are
        (sub,) = lunacy.subpaths({"_t": "PATH", "size": [100, 50], "points": [
            [0, 0, 4, 0, 0.2, 0], [1, 0, 3, 0, 1, 0.4, 0.8, 0], [1, 1], [0, 0, 5, 0, 0, 0, 0, 0.6]]})
        self.assertTrue(sub["closed"])
        self.assertEqual(sub["nodes"], [[0, 0, 0, 30, 20, 0],              # (the last point is the first: its way in kept)
                                        [100, 0, -20, 0, 0, 20], [100, 50, 0, 0, 0, 0]])
        (line,) = lunacy.subpaths({"_t": "LINE", "size": [10, 0], "open": True, "points": [[0, 0], [1, 0]]})
        self.assertEqual((line["closed"], len(line["nodes"])), (False, 2))

    def test_corner_radius(self):
        (sub,) = lunacy.subpaths({"_t": "RECT", "edited": True, "size": [100, 50],
                                  "points": [[0, 0, 0, 10], [1, 0, 0, 10], [1, 1], [0, 1]]})
        a, b = sub["nodes"][:2]
        self.assertEqual(len(sub["nodes"]), 6)
        self.assertEqual([round(v, 6) for v in a[:2] + b[:2]], [0, 10, 10, 0])     # (10 px along each side)
        self.assertAlmostEqual(a[5], -10 * K, 3)                         # (the arc's handles)
        self.assertAlmostEqual(b[2], -10 * K, 3)

    def test_circle_is_a_path_and_drawn(self):
        dot = {"_t": "PATH", "id": "c", "name": "Dot", "transform": [50, 0], "size": [100, 100], "points": CIRCLE, "fill": "F"}
        line = {"_t": "LINE", "id": "l", "transform": [0, 90], "size": [40, 0], "open": True, "points": [[0, 0], [1, 0]],
                "border": "00F", "thickness": 4}
        page = {"id": "pg", "layers": [{"_t": "FRAME", "id": "f", "name": "Dot", "size": [200, 100], "fill": "0",
                                        "layers": [dot, line]}]}
        path = os.path.join(self.dir, "Dot.free")
        write(path, {"document.json": {"id": "d", "pages": ["pg"]}, "meta.json": {}, "pages/pg.json": page})
        root = project.new(200, 100, 30.0)
        ids, warnings = lunacy.import_file(root, path, os.path.join(self.dir, "Media"))
        self.assertEqual(warnings, [])
        bg, circle, stroke = layers(root, ids[0])
        p = circle["asset"]
        self.assertEqual((p["family"], p["fill"], len(p["paths"][0]["nodes"])), ("path", True, 4))
        self.assertTrue(any(p["paths"][0]["nodes"][0][2:6]))
        self.assertEqual((stroke["asset"]["fill"], stroke["asset"]["stroke_on"], stroke["asset"]["paths"][0]["closed"]),
                         (False, True, False))
        self.assertEqual(stroke["asset"]["stroke_color"][:3], [0, 0, 1])
        view, t = renderexport.static_view(root, root["compounds"][ids[0]])
        out = os.path.join(self.dir, "dot.png")
        renderexport.still(view, t, (200, 100), out)
        with Image.open(out) as im:
            im = im.convert("RGB")
            self.assertEqual(im.getpixel((100, 50)), (255, 255, 255))
            self.assertEqual(im.getpixel((60, 8)), (0, 0, 0))            # (inside the box, outside the circle)
            white = sum(1 for x in range(50, 150) for y in range(100) if im.getpixel((x, y))[0] > 128)
            self.assertAlmostEqual(white / (3.14159 * 50 * 50), 1, delta=0.03)
            self.assertGreater(im.getpixel((20, 90))[2], 200)            # (the line)

    def test_curves_in_an_svg(self):
        """A masked group is drawn as an SVG: its curves as C."""
        group = {"_t": "GROUP", "id": "g", "size": [100, 100], "layers": [
            {"_t": "RECT", "id": "m", "mask": True, "size": [50, 100], "fill": "F"},
            {"_t": "PATH", "id": "c", "size": [100, 100], "points": CIRCLE, "fills": [{"color": "F00"}]}]}
        b = lunacy.Builder({"vars": {}, "components": {}}, {"_t": "FRAME", "size": [100, 100], "layers": [group]}, 1.0)
        d = lunacy.SvgWriter(b).d(group["layers"][1])
        self.assertEqual(d.count("C"), 4)
        self.assertEqual(lunacy._moved_d(d, (1, 0, 5, 0, 1, 5)).count("C"), 4)

    def test_like_lunacy_draws_it(self):
        """The 「text」 icon of the project's own icon/media-library-kinds/_icon.free (nested shapes of curves) against the SVG Lunacy exported of it."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        doc = lunacy.read(os.path.join(here, "icon", "media-library-kinds", "_icon.free"))
        frame = next(f for f in doc["frames"] if f.get("name") == "text")
        root = project.new(384, 224, 30.0)
        kid, warnings = lunacy.add_component(root, doc, frame, os.path.join(self.dir, "Media"))
        self.assertEqual(warnings, [])
        self.assertEqual([c["asset"]["family"] for c in layers(root, kid)], ["path"])
        view, t = renderexport.static_view(root, root["compounds"][kid])
        out = os.path.join(self.dir, "text.png")
        renderexport.still(view, t, (384, 224), out)
        want = QImage(384, 224, QImage.Format_ARGB32)
        want.fill(Qt.transparent)
        painter = QPainter(want)
        QSvgRenderer(os.path.join(here, "icon", "media-library-kinds", "text.svg")).render(painter)
        painter.end()
        ref = os.path.join(self.dir, "ref.png")
        want.save(ref)
        with Image.open(out) as a, Image.open(ref) as b:
            got = np.asarray(a.convert("RGBA"), dtype=float)[..., 3]              # (white on nothing)
            alpha = np.asarray(b.convert("RGBA"), dtype=float)[..., 3]
        self.assertGreater((alpha > 128).mean(), 0.1)
        self.assertLess(np.abs(got - alpha).mean(), 2.0)
        self.assertLess((np.abs(got - alpha) > 64).mean(), 0.002)



def picture_png():
    """A 40 x 20 picture: red on the left half, blue on the right."""
    import io
    im = Image.new("RGB", (40, 20), (255, 0, 0))
    im.paste((0, 0, 255), (20, 0, 40, 20))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


class StressTest(unittest.TestCase):
    """What real designs (a Discord and a Terminal mock-up) use: pictures, blurs, ovals, texts in shapes, styled text."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.media = os.path.join(self.dir, "Media")
        self.was = gpu.enabled
        gpu.enabled = False
        self.addCleanup(setattr, gpu, "enabled", self.was)

    def build(self, layers_, size=(200, 100), fill="0", fills=None):
        frame = {"_t": "FRAME", "id": "f", "name": "T", "size": list(size), "layers": layers_}
        frame.update({"fills": fills} if fills else {"fill": fill})
        page = {"id": "pg", "layers": [frame]}
        path = os.path.join(self.dir, "T.free")
        with zipfile.ZipFile(path, "w") as z:
            for name, data in {"document.json": {"id": "d", "pages": ["pg"]}, "meta.json": {}, "pages/pg.json": page}.items():
                z.writestr(name, json.dumps(data))
            z.writestr("images/p.png", picture_png())
        root = project.new(*size, 30.0)
        ids, warnings = lunacy.import_file(root, path, self.media)
        self.assertEqual(warnings, [])
        return root, ids[0]

    def draw(self, root, kid, size=(200, 100)):
        view, t = renderexport.static_view(root, root["compounds"][kid])
        out = os.path.join(self.dir, "out.png")
        renderexport.still(view, t, size, out)
        with Image.open(out) as im:
            return im.convert("RGBA")

    def test_picture_fill_covers_and_is_cut_to_its_box(self):
        pic = {"_t": "RECT", "id": "p", "transform": [50, 0], "size": [100, 100],
               "fills": [{"type": 4, "color": "80", "pattern": {"type": 1, "image": "p.png"}}]}
        root, kid = self.build([pic])
        (bg, c) = layers(root, kid)
        self.assertEqual((c["type"], c["media"]["width"], c["media"]["height"]), ("image", 40, 20))
        self.assertAlmostEqual(c["transform"]["scale"], 1.0)                   # (100 high: 5 x - as much as fitting the canvas)
        self.assertEqual(c["mask"]["kind"], "path")
        im = self.draw(root, kid)
        self.assertEqual(im.getpixel((60, 50))[:3], (255, 0, 0))
        self.assertEqual(im.getpixel((140, 50))[:3], (0, 0, 255))
        self.assertEqual(im.getpixel((20, 50))[:3], (0, 0, 0))               # (the picture is 200 wide: cut to the box)

    def files(self):
        return sorted(os.path.relpath(os.path.join(d, n), self.dir).replace("\\", "/") for d, _dirs, names in os.walk(self.dir) for n in names)

    def import_picture(self, image):
        """A design whose one layer is filled with the picture named image (its zip has it under that name) imported, with
        Media/Lunacy there already and three folders deep; the files made."""
        self.media = os.path.join(self.dir, "a", "b", "Media")
        os.makedirs(os.path.join(self.media, "Lunacy"))
        path = os.path.join(self.dir, "T.free")
        pic = {"_t": "RECT", "id": "p", "size": [100, 100], "fills": [{"type": 4, "pattern": {"type": 1, "image": image}}]}
        page = {"id": "pg", "layers": [{"_t": "FRAME", "id": "f", "name": "T", "size": [200, 100], "layers": [pic]}]}
        write(path, {"document.json": {"id": "d", "pages": ["pg"]}, "meta.json": {}, "pages/pg.json": page})
        with zipfile.ZipFile(path, "a") as z:
            z.writestr("images/" + image, picture_png())
        lunacy.import_file(project.new(200, 100, 30.0), path, self.media)
        return [f for f in self.files() if f != "T.free"]

    def test_a_pictures_name_cannot_lead_out_of_the_media_folder(self):
        for image in ("..\\..\\..\\evil.png", "../../../evil.png"):
            with self.subTest(image=image):
                made = self.import_picture(image)
                self.assertEqual([f for f in made if not f.startswith("a/b/Media/Lunacy/")], [])
                # (the picture itself still comes in, and no .tmp stays; but on Windows zipfile reads every \ in the zip's names
                # as /, so there no picture of that name is found in it: turned down)
                found = os.sep == "/" or "\\" not in image
                self.assertEqual(made, ["a/b/Media/Lunacy/evil.png"] if found else [])
            shutil.rmtree(os.path.join(self.dir, "a"))

    def test_a_pictures_name_that_is_no_file_name_is_not_written(self):
        for image in ("..", "x\\..", "x/.", "x\\"):
            with self.subTest(image=image):
                self.assertEqual([f for f in self.import_picture(image) if not f.endswith(".svg")], [])
            shutil.rmtree(os.path.join(self.dir, "a"))

    def test_a_pictures_name_with_a_nul_is_turned_down_as_any_other(self):
        """It cannot be made, and the import goes on. (Linux's realpath raises ValueError for such a name,
        Windows's gives it back: raised here on both.)"""
        real = os.path.realpath

        def realpath(p, *a, **kw):
            if "\0" in os.fspath(p):
                raise ValueError("lstat: embedded null character in path")
            return real(p, *a, **kw)
        with mock.patch.object(lunacy.os.path, "realpath", realpath):
            self.assertEqual([f for f in self.import_picture("a\0b.png") if not f.endswith(".svg")], [])

    def test_a_link_in_the_media_folder_is_not_followed_out_of_it(self):
        b = lunacy.Builder({"path": os.path.join(self.dir, "T.free")}, {"size": [200, 100]}, 1.0, self.media)
        with zipfile.ZipFile(b.doc["path"], "w") as z:
            z.writestr("images/p.png", picture_png())
        os.makedirs(os.path.join(self.media, "Lunacy"))
        try:
            os.symlink(os.path.join(self.dir, "outside.png"), os.path.join(self.media, "Lunacy", "p.png"))
        except OSError:
            self.skipTest("no links here")
        with self.assertRaises(lunacy.Unsupported):
            b.picture("p.png")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "outside.png")))

    def test_blurs(self):
        """A layer's blur: a 模糊 on it; a background blur: a 模糊 on what is under it (套用至背景), the layer drawn over it."""
        soft = {"_t": "RECT", "id": "a", "size": [50, 50], "fill": "F", "blur": {"radius": 8}}
        glass = {"_t": "RECT", "id": "b", "transform": [100, 0], "size": [100, 100], "fill": "40000000",
                 "blur": {"type": 3, "radius": 20}}
        group = {"_t": "GROUP", "id": "g", "size": [50, 50], "opacity": 0.5, "blur": {"radius": 4}, "layers": [
            {"_t": "RECT", "id": "c", "size": [10, 10], "fill": "F00"}, {"_t": "OVAL", "id": "d", "size": [10, 10], "fill": "0F0"}]}
        root, kid = self.build([soft, glass, group])
        _bg, a, b, g = layers(root, kid)
        # (KiaseCut's 模糊 大小 is 1.5 x Lunacy's radius: sigma radius / 2 there, size / 3 here)
        self.assertEqual((a["effects"][0]["filter"], a["effects"][0]["params"]["radius"], a.get("backdrop")), ("builtin:blur", 12, None))
        self.assertEqual((b["effects"][0]["params"]["radius"], b["backdrop"]), (30, {"on": True, "hide": False}))
        self.assertEqual((g["type"], g["transform"]["opacity"], g["effects"][0]["params"]["radius"]), ("group", 0.5, 6))
        self.assertEqual(len(g["tracks"]), 2)

    def test_oval_is_a_path(self):
        root, kid = self.build([{"_t": "OVAL", "id": "o", "transform": [50, 0], "size": [100, 100], "fill": "F"}])
        (_bg, o) = layers(root, kid)
        self.assertEqual((o["asset"]["family"], len(o["asset"]["paths"][0]["nodes"])), ("path", 4))
        im = self.draw(root, kid)
        self.assertEqual(im.getpixel((100, 50))[:3], (255, 255, 255))
        self.assertEqual(im.getpixel((55, 5))[:3], (0, 0, 0))

    def test_arcs(self):
        """An OVAL with startAngle / angle / ratio: a slice or a ring of it; -270° draws the same as 90° (as Lunacy does)."""
        (pie,) = lunacy.subpaths({"_t": "OVAL", "size": [100, 100], "angle": -4.712389})
        self.assertEqual(pie["nodes"][-1][:2], [50, 50])                   # (to the middle and back)
        self.assertEqual([round(v, 3) for v in pie["nodes"][0][:2] + pie["nodes"][1][:2]], [100, 50, 50, 100])
        ring = lunacy.subpaths({"_t": "OVAL", "size": [100, 100], "ratio": 0.5, "startAngle": 1.0})
        self.assertEqual([len(sub["nodes"]) for sub in ring], [4, 4])
        root, kid = self.build([{"_t": "OVAL", "id": "o", "transform": [50, 0], "size": [100, 100], "fill": "F",
                                 "angle": -4.712389, "ratio": 0.5}])
        im = self.draw(root, kid)
        self.assertEqual(im.getpixel((140, 60))[:3], (255, 255, 255))      # (the quarter from 0° to 90°, y down)
        self.assertEqual(im.getpixel((60, 40))[:3], (0, 0, 0))
        self.assertEqual(im.getpixel((100, 50))[:3], (0, 0, 0))            # (the hole)

    def test_blend_modes_and_unfilled_background_blur(self):
        over = {"_t": "RECT", "id": "a", "size": [100, 100], "fill": "F", "blendMode": 10}
        glass = {"_t": "RECT", "id": "b", "transform": [100, 0], "size": [100, 100], "blur": {"type": 3, "radius": 10}}
        root, kid = self.build([over, glass], fill="F")
        _bg, a, b = layers(root, kid)
        self.assertEqual(a["blend"], "difference")
        self.assertEqual((b["asset"]["fill"], b["backdrop"]["on"], b["effects"][0]["params"]["radius"]), (False, True, 15))
        self.assertEqual(self.draw(root, kid).getpixel((50, 50))[:3], (0, 0, 0))   # (white minus white)

    def test_ranges_count_utf16(self):
        """Lunacy's style ranges count UTF-16: a letter past U+FFFF (a Nerd Font icon) is two."""
        text = "\U000f00e8 ab"
        t = {"_t": "TEXT", "id": "t", "size": [100, 30], "text": text, "fontSize": 20, "inlines": [
            {"range": [0, 2], "fill": "F"}, {"range": [3, 4], "fill": "F00"}]}
        root, kid = self.build([t])
        (_bg, c) = layers(root, kid)
        self.assertEqual([s["range"] for s in c["text"]["styles"]], [[0, 2], [2, 4]])

    def test_text_in_a_shape(self):
        """A SHAPE of one TEXT is that text; with a layer cut out of it, one path of the words' outlines."""
        text = {"_t": "TEXT", "id": "t", "size": [200, 50], "text": "Hi", "fontSize": 40, "fills": [{"color": "F"}]}
        alone = {"_t": "SHAPE", "id": "s1", "size": [200, 50], "fill": "F00", "layers": [text]}
        cut = {"_t": "SHAPE", "id": "s2", "transform": [0, 50], "size": [200, 50], "fill": "F", "layers": [
            text, {"_t": "RECT", "id": "r", "boolOp": 1, "size": [200, 25]}]}
        root, kid = self.build([alone, cut])
        _bg, t, p = layers(root, kid)
        self.assertEqual((t["type"], t["text"]["content"], t["text"]["color"]), ("text", "Hi", [1, 0, 0]))
        self.assertEqual(p["asset"]["family"], "path")
        self.assertGreater(p["asset"]["paths"][0]["nodes"][0][1], 0)       # (its top half cut away)

    def test_styled_text(self):
        """A text whose size and colours are in its styles ("inlines": fontSize, fill / fills, ranges up to and with their last
        letter); one that grows with its words gets room so it wraps nowhere."""
        t = {"_t": "TEXT", "id": "t", "size": [100, 30], "text": "ab cd", "inlines": [
            {"range": [0, 1], "fontSize": 20, "fills": [{"color": "F"}]}, {"range": [2, 4], "fontSize": 20, "fill": "F00"}]}
        root, kid = self.build([t])
        (_bg, c) = layers(root, kid)
        spec = c["text"]
        self.assertEqual([s["range"] for s in spec["styles"]], [[0, 2], [2, 5]])
        self.assertEqual([s["color"] for s in spec["styles"]], [[1, 1, 1], [1, 0, 0]])
        self.assertAlmostEqual(spec["size"] * 11.13 * 100 / 1080, 20, places=2)
        self.assertAlmostEqual(spec["box_w"], 150 * 1080 / 100, places=1)  # (1.5 x, its left edge kept)
        self.assertAlmostEqual(c["transform"]["x"], (75 - 100) / 100)


    def test_a_group_turns_about_the_middle_of_what_is_in_it(self):
        from kiasecut import canvasgeo
        box = lambda i, x, y, w, h: {"_t": "RECT", "id": i, "pos": [x, y], "size": [w, h], "fill": "FF0000"}      # noqa: E731
        inner = {"_t": "GROUP", "id": "h", "name": "inner", "size": [20, 20], "pos": [40, 10], "layers": [box("c", 0, 0, 20, 20)]}
        outer = {"_t": "GROUP", "id": "g", "name": "outer", "size": [60, 30], "layers": [box("a", 0, 0, 30, 30), inner]}
        root, kid = self.build([outer])
        comp = root["compounds"][kid]
        W, H = comp["width"], comp["height"]
        got = {c["name"]: canvasgeo.layer_box(c, W, H, 0, 30.0) for c in project.walk_clips(comp["tracks"]) if project.is_group(c)}
        self.assertEqual(set(got), {"outer", "inner"})
        k = W / 200
        for name, (x, y) in (("outer", (30, 15)), ("inner", (50, 20))):
            self.assertAlmostEqual(got[name].pivot_pt().x() / k, x, delta=0.05, msg=name)
            self.assertAlmostEqual(got[name].pivot_pt().y() / k, y, delta=0.05, msg=name)

    def test_groups_kept_and_blur_sees_through(self):
        """Lunacy's groups stay groups (by name, nested as they were); a background blur in one still blurs what is under it."""
        red = {"_t": "RECT", "id": "a", "size": [100, 100], "fill": "F00"}
        blue = {"_t": "RECT", "id": "b", "transform": [100, 0], "size": [100, 100], "fill": "00F"}
        glass = {"_t": "RECT", "id": "c", "transform": [50, 0], "size": [100, 100], "blur": {"type": 3, "radius": 20}}
        inner = {"_t": "GROUP", "id": "g2", "name": "Inner", "size": [200, 100], "layers": [glass]}
        root, kid = self.build([red, blue, {"_t": "GROUP", "id": "g1", "name": "Outer", "size": [200, 100], "layers": [inner]}])
        _bg, _r, _b, outer = layers(root, kid)
        (mid,) = [t["clips"][0] for t in outer["tracks"]]
        self.assertEqual((outer["name"], mid["name"], mid["blend"]), ("Outer", "Inner", "pass_through"))
        r, _g, b, _a = self.draw(root, kid).getpixel((100, 50))
        self.assertTrue(60 < r < 200 and 60 < b < 200, (r, b))              # (red and blue blurred together)

    def test_blur_in_a_mask_sees_what_is_under_it(self):
        """A background blur in a masked group blurs what is under the group (穿透), inside the mask only."""
        red = {"_t": "RECT", "id": "a", "size": [100, 100], "fill": "F00"}
        blue = {"_t": "RECT", "id": "b", "transform": [100, 0], "size": [100, 100], "fill": "00F"}
        masked = {"_t": "GROUP", "id": "g", "size": [200, 100], "layers": [
            {"_t": "RECT", "id": "m", "mask": True, "transform": [50, 0], "size": [100, 100], "fill": "0000"},
            {"_t": "RECT", "id": "c", "transform": [50, 0], "size": [100, 100], "blur": {"type": 3, "radius": 20}}]}
        root, kid = self.build([red, blue, masked])
        (mg,) = [t["clips"][0] for t in layers(root, kid)[-1]["tracks"] if t["clips"][0].get("matte", {}).get("on")]
        self.assertEqual((mg["blend"], mg["matte"]["on"]), ("pass_through", True))
        im = self.draw(root, kid)
        r, _g, b, _a = im.getpixel((100, 50))
        self.assertTrue(60 < r < 200 and 60 < b < 200, (r, b))              # red and blue blurred together
        self.assertEqual(im.getpixel((20, 50))[:3], (255, 0, 0))             # outside the mask: as it was
        self.assertEqual(im.getpixel((180, 50))[:3], (0, 0, 255))

    def test_hidden_layers_are_on_hidden_tracks(self):
        """A hidden layer is made all the same, on a hidden track (not drawn); a hidden mask cuts nothing."""
        mask = {"_t": "RECT", "id": "m", "size": [10, 10], "fill": "F", "mask": True, "visible": False}
        red = {"_t": "RECT", "id": "a", "size": [100, 100], "fill": "F00"}
        ghost = {"_t": "RECT", "id": "b", "transform": [100, 0], "size": [100, 100], "fill": "00F", "hidden": True}
        root, kid = self.build([{"_t": "GROUP", "id": "g", "name": "G", "size": [200, 100], "layers": [mask, red, ghost]}])
        _bg, g = layers(root, kid)
        tracks = g["tracks"]
        self.assertEqual([(t["clips"][0]["type"], bool(t.get("hidden"))) for t in tracks],
                         [("image", True), ("image", False), ("image", True)])
        self.assertEqual(tracks[2]["clips"][0]["asset"]["color"], [0, 0, 1, 1])
        im = self.draw(root, kid)
        self.assertEqual(im.getpixel((50, 50))[:3], (255, 0, 0))            # (not cut by the hidden mask)
        self.assertEqual(im.getpixel((150, 50))[:3], (0, 0, 0))             # (the hidden one not drawn)

    def test_linear_gradient_is_native(self):
        """A linear gradient: KiaseCut's own, with Lunacy's start and end as its own ends (fill_ggeo), the stops as they are
        (past the end: the last colour)."""
        ramp = {"type": 1, "gradient": {"from": [0, 0.5], "to": [0.5, 0.5], "stops": [{"color": "F00"}, {"pos": 1, "color": "00F"}]}}
        root, kid = self.build([{"_t": "RECT", "id": "r", "transform": [50, 0], "size": [100, 100], "fills": [ramp]}])
        (_bg, c) = layers(root, kid)
        a = c["asset"]
        self.assertEqual((a["fill_type"], a["fill_gtype"], a["fill_angle"]), ("gradient", "linear", 0))
        self.assertEqual([(round(x, 6), col) for x, col in a["fill_stops"]],
                         [(0, [1, 0, 0, 1]), (1, [0, 0, 1, 1])])
        self.assertEqual([round(v, 6) for v in a["fill_ggeo"][:4]], [0, 0.5, 0.5, 0.5])
        im = self.draw(root, kid)
        self.assertEqual(im.getpixel((140, 50))[:3], (0, 0, 255))
        r, _g, b, _a = im.getpixel((75, 50))
        self.assertLess(abs(r - b), 30)                                     # (half way)
        self.assertGreater(im.getpixel((51, 50))[0], 240)

    def test_radial_gradient_keeps_its_ellipse(self):
        """A radial gradient whose two axes differ (to, side): the same ellipse, not a circle."""
        glow = {"type": 1, "gradient": {"type": 1, "from": [0.5, 0.5], "to": [1, 0.5], "side": [0.5, 0.6],
                                        "stops": [{"color": "F"}, {"pos": 1, "color": "0"}]}}
        root, kid = self.build([{"_t": "RECT", "id": "r", "transform": [50, 0], "size": [100, 100], "fills": [glow]}])
        (_bg, c) = layers(root, kid)
        self.assertEqual((c["asset"]["fill_gtype"], c["asset"]["fill_ggeo"]), ("radial", [0.5, 0.5, 1, 0.5, 0.5, 0.6]))
        im = self.draw(root, kid)
        across, down = im.getpixel((140, 50))[0], im.getpixel((100, 58))[0]  # (0.8 of each axis)
        self.assertLess(abs(across - down), 12)
        self.assertLess(abs(across - 51), 15)
        self.assertLess(im.getpixel((100, 70))[0], 3)                       # (past the short axis)

    def test_gradient_background_and_border(self):
        ramp = {"type": 1, "gradient": {"from": [0.5, 0], "to": [0.5, 1], "stops": [{"color": "F"}, {"pos": 1, "color": "0"}]}}
        line = {"_t": "RECT", "id": "r", "transform": [50, 25], "size": [100, 50], "borders": [dict(ramp, thickness=4)]}
        root, kid = self.build([line], fills=[ramp])
        bg, r = layers(root, kid)
        self.assertEqual((bg["asset"]["family"], bg["asset"]["fill_type"], bg["asset"]["fill_angle"]), ("rect", "gradient", 90))
        self.assertEqual((r["asset"]["fill"], r["asset"]["stroke_type"], r["asset"]["stroke_gtype"]), (False, "gradient", "linear"))
        im = self.draw(root, kid)
        self.assertGreater(im.getpixel((10, 2))[0], 240)
        self.assertLess(im.getpixel((10, 97))[0], 15)

    def test_angular_and_diamond_gradients_are_native(self):
        """Lunacy's gradient types 2 and 3: KiaseCut's angular and diamond ones, round Lunacy's centre."""
        for t, kind in ((2, "angular"), (3, "diamond")):
            g = {"type": 1, "gradient": {"type": t, "from": [0.5, 0.5], "to": [1, 0.5], "side": [0.5, 1],
                                         "stops": [{"color": "F00"}, {"pos": 1, "color": "00F"}]}}
            root, kid = self.build([{"_t": "RECT", "id": "r", "transform": [50, 0], "size": [100, 100], "fills": [g]}])
            (_bg, c) = layers(root, kid)
            self.assertEqual((c["asset"]["fill_gtype"], c["asset"]["fill_ggeo"]), (kind, [0.5, 0.5, 1, 0.5, 0.5, 1]))
            im = self.draw(root, kid)
            at = (140, 52) if kind == "angular" else (100, 50)               # (just past its start / its centre: the first colour)
            self.assertGreater(im.getpixel(at)[0], 200)
            self.assertGreater(im.getpixel((140, 47) if kind == "angular" else (148, 50))[2], 200)     # (its end: the last)


if __name__ == "__main__":
    unittest.main()
