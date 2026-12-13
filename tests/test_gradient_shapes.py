"""Gradients of the built-in shapes: their own ends / ellipse (*_ggeo) for every kind, the plain look as such a shape
(assets.gradient_geo), angular and diamond ones (drawn as pictures), the vector brush the same as the SVG, and .free writing."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter, QPainterPath  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, vector  # noqa: E402

APP = QApplication.instance() or QApplication([])
RED, BLUE = [1, 0, 0, 1], [0, 0, 1, 1]


def rect(**fields):
    p = assets.make(assets.get("shape.rect"), "#ff0000", "#0000ff", 1080, 1080)
    p.update(w=200, h=100, fill_type="gradient", fill_color2="#0000ff", **fields)
    return assets.at(assets.normalize(p), 0)


def draw(q):
    img = QImage(200, 100, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(assets.svg(q).encode())).render(p, QRectF(0, 0, 200, 100))
    p.end()
    return img


def brushed(q):
    img = QImage(200, 100, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.translate(100, 50)
    path = QPainterPath()
    path.addRect(-100, -50, 200, 100)
    p.fillPath(path, vector.paint_of(q, "fill", 200, 100))
    p.end()
    return img


def near(a, b, tol=6):
    return all(abs(x - y) <= tol for x, y in zip(a.getRgb(), b.getRgb()))


class GradientShapeTests(unittest.TestCase):
    def test_new_kinds_are_choices(self):
        self.assertEqual([v for _n, v in assets.GRADIENT_TYPES], ["linear", "radial", "angular", "diamond"])
        self.assertEqual(assets.clean("fill_gtype", "angular"), "angular")

    def test_the_plain_look_as_a_shape_draws_the_same(self):
        """gradient_geo's shape of a plain gradient (no *_ggeo) draws just as the plain one."""
        for kind, angle in (("linear", 0), ("linear", 30), ("linear", 90), ("radial", 0)):
            plain = rect(fill_gtype=kind, fill_angle=angle)
            gtype, geo, stops = assets.gradient_geo(plain, "fill", 200, 100)
            own = rect(fill_gtype=gtype, fill_ggeo=geo, fill_stops=[[x, c] for x, c in stops])
            a, b = draw(plain), draw(own)
            for x, y in ((10, 10), (100, 50), (190, 90), (60, 80), (150, 20)):
                self.assertTrue(near(a.pixelColor(x, y), b.pixelColor(x, y)), (kind, angle, x, y))

    def test_a_linear_gradient_between_its_own_ends(self):
        img = draw(rect(fill_gtype="linear", fill_ggeo=[0.25, 0.5, 0.75, 0.5, 0.25, 1]))
        self.assertTrue(near(img.pixelColor(20, 50), img.pixelColor(49, 50)))             # (before the start: the first colour)
        self.assertGreater(img.pixelColor(20, 50).red(), 250)
        self.assertGreater(img.pixelColor(180, 50).blue(), 250)
        self.assertLess(abs(img.pixelColor(100, 50).red() - img.pixelColor(100, 50).blue()), 20)

    def test_angular_and_diamond(self):
        ang = draw(rect(fill_gtype="angular", fill_ggeo=[0.5, 0.5, 1, 0.5, 0.5, 1]))
        self.assertGreater(ang.pixelColor(190, 52).red(), 230)                           # (just past its start)
        self.assertGreater(ang.pixelColor(190, 47).blue(), 230)                          # (just before it: its end)
        self.assertLess(abs(ang.pixelColor(10, 50).red() - ang.pixelColor(10, 50).blue()), 30)   # (half way round)
        dia = draw(rect(fill_gtype="diamond", fill_ggeo=[0.5, 0.5, 1, 0.5, 0.5, 1]))
        self.assertGreater(dia.pixelColor(100, 50).red(), 240)
        self.assertTrue(near(dia.pixelColor(150, 50), dia.pixelColor(100, 75), 10))     # (as far along each axis)
        self.assertGreater(dia.pixelColor(195, 5).blue(), 240)                           # (past the diamond)

    def test_the_vector_brush_draws_as_the_svg(self):
        for kind in ("linear", "radial", "angular", "diamond"):
            q = rect(fill_gtype=kind, fill_ggeo=[0.3, 0.4, 0.8, 0.5, 0.25, 0.9])
            a, b = draw(q), brushed(q)
            for x, y in ((20, 20), (100, 50), (170, 80), (60, 70)):
                self.assertTrue(near(a.pixelColor(x, y), b.pixelColor(x, y), 12), (kind, x, y))

    def test_the_angle_turns_a_gradient_of_its_own_shape(self):
        geo = assets.turn_geo([0.25, 0.5, 0.75, 0.5, 0.25, 1], 90, 200, 100)          # (round its middle, 100 px long)
        self.assertEqual([round(v, 6) for v in geo[:4]], [0.5, 0, 0.5, 1])
        self.assertAlmostEqual(assets.geo_angle(geo, 200, 100), 90)
        geo = assets.turn_geo([0.5, 0.5, 1, 0.5, 0.5, 1], 180, 200, 100, "radial")     # (round its centre)
        self.assertEqual([round(v, 6) for v in geo], [0.5, 0.5, 0, 0.5, 0.5, 0])
        from kiasecut import edit
        level = {"width": 400, "height": 400, "tracks": [{"id": "t", "kind": "video", "clips": [
            {"id": "c", "type": "image", "start_us": 0, "duration_us": 1, "asset": dict(rect(fill_ggeo=[0.25, 0.5, 0.75, 0.5, 0.25, 1]))}]}]}
        edit.set_param(level, "c", "asset", "fill_angle", 90)
        a = level["tracks"][0]["clips"][0]["asset"]
        self.assertEqual([round(v, 6) for v in a["fill_ggeo"][:4]], [0.5, 0, 0.5, 1])

    def test_free_file_gradients(self):
        from kiasedesign import freefile
        g = freefile._gradient(rect(fill_gtype="linear", fill_ggeo=[0.25, 0.5, 0.75, 0.5, 0.25, 1]), "fill", (200, 100))["gradient"]
        self.assertEqual((g.get("type", 0), g["from"], g["to"]), (0, [0.25, 0.5], [0.75, 0.5]))
        g = freefile._gradient(rect(fill_gtype="angular", fill_ggeo=[0.5, 0.5, 1, 0.5, 0.5, 1]), "fill", (200, 100))["gradient"]
        self.assertEqual((g["type"], g["from"], g["to"], g["side"]), (2, [0.5, 0.5], [1, 0.5], [0.5, 1]))
        g = freefile._gradient(rect(fill_gtype="diamond"), "fill", (200, 100))["gradient"]
        self.assertEqual(g["type"], 3)
        g = freefile._gradient(rect(fill_gtype="radial"), "fill", (200, 100))["gradient"]
        self.assertEqual((g["type"], g["stops"][0].get("pos")), (1, 0.35))           # (the plain one: colour 1 holds to 0.35)


if __name__ == "__main__":
    unittest.main()
