"""KiaseDesign's 滴管 (I), 圖片 (M) and 切圖 (E) tools: the eyedropper's colour becomes the fill of the shapes and texts picked
(and is copied); pictures chosen land where the canvas is clicked, made to fit the artboard; a slice dragged out is kept on
the artboard under it, picked by its name, edited and deleted in the panel, exported as that part of the artboard, and
comes back from the file."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_kdesign_artboards import Base, click, drag, named  # noqa: E402

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasecut import assets  # noqa: E402
from kiasedesign import document, kdesign, shots  # noqa: E402
from kiasedesign.toolcard import TOOLS  # noqa: E402


class ToolTests(Base):
    def test_every_tool_works_now(self):
        self.assertTrue(all(t[4] for t in TOOLS.values()))

    def test_eyedropper_fills_the_shapes_picked(self):
        w, s = self.w, self.s
        ell = named(self.root, self.a, "Ellipse")
        s.select({ell["id"]}, ell["id"])
        n = w.apply_picked_colour("#123456")
        self.assertEqual(n, 1)
        self.assertEqual(assets.hex_of(named(self.root, self.a, "Ellipse")["asset"]["color"]).lower(), "#123456")
        self.assertEqual(QGuiApplication.clipboard().text(), "#123456")
        w.set_tool("eyedropper")
        bg = w.canvas.board_rect(self.a)
        pos = QPointF(bg.left() + 3, bg.bottom() - 3)          # (the demo's background there)
        click(w.preview, pos)
        shots.settle()
        self.assertEqual(w.tool, "select")
        got = QColor(assets.hex_of(named(self.root, self.a, "Ellipse")["asset"]["color"]))
        self.assertLess(abs(got.red() - 0xf4) + abs(got.green() - 0xf1) + abs(got.blue() - 0xea), 12)

    def test_pictures_land_where_clicked_and_fit(self):
        w, s = self.w, self.s
        d = tempfile.mkdtemp(prefix="kd-img-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        path = os.path.join(d, "big.png")
        img = QImage(3000, 1000, QImage.Format_ARGB32)
        img.fill(QColor("#336699"))
        img.save(path)
        x0, y0, bw, bh = document.rect_of(self.root, self.b)
        made = w.place_images([path], (x0 + bw / 2, y0 + bh / 2))
        self.assertEqual(len(made), 1)
        self.assertEqual(s.kid, self.b)
        b = w.design.box_of(s.selected_clips()[0])
        self.assertLessEqual(b.w, bw + 0.5)
        self.assertAlmostEqual(b.cx, bw / 2, delta=1)
        w.pending_images = [path]
        w.canvas_tools.set("image")
        w.on_tool_click("image", w.canvas.board_rect(self.c).center())
        self.assertEqual(s.kid, self.c)
        self.assertEqual(w.tool, "select")

    def test_slices(self):
        w, s = self.w, self.s
        w.set_tool("slice")
        r = w.canvas.board_rect(self.a)
        drag(w.preview, QPointF(r.left() + r.width() * 0.1, r.top() + r.height() * 0.1),
             QPointF(r.left() + r.width() * 0.4, r.top() + r.height() * 0.5))
        shots.settle()
        self.assertEqual(w.tool, "select")
        sls = document.slices(self.root["compounds"][self.a])
        self.assertEqual(len(sls), 1)
        self.assertEqual(w.picked_slice()[1]["id"], sls[0]["id"])
        self.assertEqual(w.design.kind, "slice")
        w.design.set_value("sl:w", 200)
        w.design.set_value("sl:h", 100)
        w.set_slice("name", "hero")
        sl = w.picked_slice()[1]
        self.assertEqual((sl["w"], sl["h"], sl["name"]), (200, 100, "hero"))
        click(w.preview, QPointF(r.right() + 40, r.bottom() + 40))      # (a click on the workspace)
        shots.settle()
        self.assertIsNone(w.picked_slice())
        click(w.preview, w.canvas.slice_label(self.a, sl).center())
        shots.settle()
        self.assertEqual(w.picked_slice()[1]["id"], sl["id"])
        d = tempfile.mkdtemp(prefix="kd-slice-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        out = w.export_files(d, [{"scale": 2, "suffix": "", "format": "PNG"}])
        self.assertEqual([os.path.basename(p) for p in out], ["hero.png"])
        self.assertEqual(QImage(out[0]).size().width(), 400)
        path = os.path.join(d, "s.kdesign")
        kdesign.write(path, s.root, preview=False)
        self.assertEqual(document.slices(kdesign.read(path)[0]["compounds"][self.a])[0]["name"], "hero")
        w.layer_action("delete")
        self.assertEqual(document.slices(self.root["compounds"][self.a]), [])
        s.undo()
        self.assertEqual(len(document.slices(self.root["compounds"][self.a])), 1)
        w.set_slices_shown(False)
        self.assertIsNone(w.canvas.slice_at(w.canvas.slice_label(self.a, sl).center()))

    def test_a_name_half_typed_stays_off_the_next_slice(self):
        """A slice's name typed without Enter, then another slice clicked on the canvas: that one keeps its own name."""
        w = self.w
        r = w.canvas.board_rect(self.a)
        for name, top in (("one", 0.1), ("two", 0.6)):
            w.set_tool("slice")
            drag(w.preview, QPointF(r.left() + r.width() * 0.1, r.top() + r.height() * top),
                 QPointF(r.left() + r.width() * 0.5, r.top() + r.height() * (top + 0.25)))
            shots.settle()
            w.set_slice("name", name)
        w.activateWindow()
        w.design.refresh()
        field = w.design.fields["sl:name"]
        field.setFocus()
        shots.settle()
        self.assertTrue(field.hasFocus())
        field.selectAll()
        QTest.keyClicks(field, "typed")
        first = document.slices(self.root["compounds"][self.a])[0]
        click(w.preview, w.canvas.slice_label(self.a, first).center())
        shots.settle()
        self.assertEqual(w.picked_slice()[1]["id"], first["id"])
        self.assertEqual(document.slices(self.root["compounds"][self.a])[0]["name"], "one")


if __name__ == "__main__":
    unittest.main()
