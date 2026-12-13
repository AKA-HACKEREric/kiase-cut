"""An artboard's own paint as a layer's (boardpaint): a gradient or picture background, an outline, rounded corners - in the
right panel and its colour picker, drawn on the canvas / in pictures / in SVG, kept by .kdesign and .free, carried to
KiaseCut (the link's fill and outline layers, a copy pasted there)."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import assets, edit  # noqa: E402
from kiasecut.importers.kdesign import board_assets  # noqa: E402
from kiasedesign import boardpaint, document, freefile, kdesign, shots, vectorout  # noqa: E402
from kiasedesign.props import set_board_paint  # noqa: E402

GRAD = {"fill_type": "gradient", "fill_gtype": "linear", "fill_ggeo": [0, 0.5, 1, 0.5, 0, 1],
        "fill_stops": [[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]]}


def board(root):
    return root["compounds"][document.first_artboard(root)]


class BoardPaintTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root, self.kid = document.new((200, 100))
        self.lvl = self.root["compounds"][self.kid]

    def test_plain_stays_plain(self):
        self.assertTrue(boardpaint.plain(self.lvl))
        img = document.picture(self.root, self.kid)
        self.assertEqual(img.pixelColor(100, 50).name(), "#ffffff")

    def test_gradient_outline_and_corners_in_its_picture(self):
        set_board_paint(self.lvl, dict(GRAD, stroke_on=True, stroke=6, stroke_color="#00ff00", radius=30))
        self.assertFalse(boardpaint.plain(self.lvl))
        img = document.picture(self.root, self.kid)
        self.assertGreater(img.pixelColor(20, 50).red(), 200)
        self.assertGreater(img.pixelColor(180, 50).blue(), 200)
        self.assertEqual(img.pixelColor(1, 1).alpha(), 0)                     # (the rounded corner)
        self.assertGreater(img.pixelColor(100, 2).green(), 200)               # (the outline, inside)

    def test_the_colour_and_switch_stay_where_they_were(self):
        set_board_paint(self.lvl, {"color": "#336699", "fill": False, "radius": 4})
        self.assertEqual((self.lvl["design_fill"], self.lvl["design_fill_on"], self.lvl["design_paint"]["radius"]),
                         ("#336699", False, 4))
        with self.assertRaises(edit.EditError):
            set_board_paint(self.lvl, {"points": 5})

    def test_kdesign_round_trip(self):
        set_board_paint(self.lvl, dict(GRAD, stroke_on=True, stroke=3, radius=12))
        path = os.path.join(self.dir, "a.kdesign")
        kdesign.write(path, self.root)
        root, _kept = kdesign.read(path)
        got = board(root)
        self.assertEqual(got["design_paint"], self.lvl["design_paint"])
        self.assertTrue(got["design_fill_on"])

    def test_a_picture_background_is_embedded(self):
        from PySide6.QtGui import QColor, QImage
        pic = os.path.join(self.dir, "p.png")
        im = QImage(8, 8, QImage.Format_RGB32)
        im.fill(QColor("#00ff00"))
        im.save(pic)
        set_board_paint(self.lvl, {"fill_type": "image", "fill_image": pic})
        path = os.path.join(self.dir, "b.kdesign")
        kdesign.write(path, self.root)
        os.remove(pic)
        root, _kept = kdesign.read(path)
        got = board(root)["design_paint"]["fill_image"]
        self.assertTrue(os.path.isfile(got), got)
        self.assertGreater(document.picture(root, document.first_artboard(root)).pixelColor(100, 50).green(), 200)

    def test_free_round_trip(self):
        set_board_paint(self.lvl, dict(GRAD, stroke_on=True, stroke=3, stroke_color="#00ff00", radius=12))
        path = os.path.join(self.dir, "a.free")
        freefile.write(path, self.root)
        root, _src = freefile.read(path)
        got = board(root)
        p = got["design_paint"]
        self.assertEqual((p["fill_type"], p["fill_gtype"], p["stroke_on"], round(p["radius"])), ("gradient", "linear", True, 12))
        self.assertEqual([round(v, 4) for v in p["fill_ggeo"][:4]], [0, 0.5, 1, 0.5])
        self.assertFalse(any(c.get("asset") for t in got["tracks"] for c in t["clips"]))   # (no background layer)

    def test_svg_and_kiasecut(self):
        set_board_paint(self.lvl, dict(GRAD, stroke_on=True, stroke=3, radius=12))
        text = vectorout.svg_text(vectorout.plan(self.root, self.lvl, None, 0, self.lvl))
        self.assertIn("linearGradient", text)
        self.assertIn("clip-path", text)
        fill, outline = board_assets(self.lvl)
        self.assertEqual((fill["family"], fill["fill_type"], fill["stroke_on"]), ("rect", "gradient", False))
        self.assertEqual((outline["fill"], outline["stroke_on"]), (False, True))
        self.lvl["design_paint"] = {}
        fill, outline = board_assets(self.lvl)
        self.assertEqual((fill["family"], outline), ("solid", None))           # (as before: a 純色)


class BoardPanelTests(unittest.TestCase):
    def setUp(self):
        from kiasedesign.window import DesignWindow
        self.w = DesignWindow(*document.demo())
        self.w.resize(1600, 960)
        self.w.show()
        shots.settle(10)
        self.w.fit_all()
        shots.settle()
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def test_the_artboard_gets_a_gradient_an_outline_and_corners(self):
        w = self.w
        w.session.select_artboard()
        shots.settle()
        d = w.design
        lvl = w.session.level()
        self.assertTrue(d.fields["radius"].isEnabled())
        d.set_value("radius", 24)
        self.assertEqual(lvl["design_paint"]["radius"], 24)
        d.set_value("stroke_on", True)
        shots.settle()
        self.assertTrue(lvl["design_paint"]["stroke_on"])
        pick = d.pick("color", d.fields["color"])
        shots.settle()
        self.assertTrue(pick.types["radial"].isEnabled())
        pick.types["radial"].click()
        shots.settle()
        lvl = w.session.level()
        self.assertEqual((lvl["design_paint"]["fill_type"], lvl["design_paint"]["fill_gtype"]), ("gradient", "radial"))
        h = w.canvas.gradient
        _t, _g, _geo, _st, pts = h.state()
        r = w.canvas.board_rect(w.session.kid)
        self.assertAlmostEqual(pts["from"].x(), r.center().x(), delta=1)       # (the handles on the artboard)
        pick.turn(90)
        self.assertEqual(len(w.session.level()["design_paint"]["fill_ggeo"]), 6)
        w.session.undo()
        shots.settle()
        self.assertNotIn("fill_ggeo", w.session.level().get("design_paint") or {})


if __name__ == "__main__":
    unittest.main()
