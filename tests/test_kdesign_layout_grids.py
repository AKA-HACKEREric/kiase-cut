"""KiaseDesign's 佈局指南 (layout grids): an artboard's columns / rows / square grid - their bands, the lines a drag settles on,
the 佈局指南 card that adds, edits and removes them (one undo step each), 版面格線 that hides them, and the .kdesign file."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import shiboken6  # noqa: E402
from test_kdesign_artboards import Base  # noqa: E402

from kiasedesign import document, kdesign, shots  # noqa: E402


class ModelTests(unittest.TestCase):
    def test_bands(self):
        g = dict(document.new_grid("columns"), count=4, gutter=20, margin=10)
        self.assertEqual(document.grid_bands(g, 1000), [(10, 240), (260, 490), (510, 740), (760, 990)])
        g.update(align="center", width=100, offset=0)
        b = document.grid_bands(g, 1000)
        self.assertEqual(b[0][0], (1000 - 460) / 2)
        g.update(align="end", offset=30)
        self.assertEqual(document.grid_bands(g, 1000)[-1][1], 970)
        lvl = {"width": 100, "height": 50, "design_grids": [dict(document.new_grid("grid"), size=25),
                                                            dict(document.new_grid("rows"), visible=False)]}
        xs, ys = document.grid_lines(lvl)
        self.assertEqual(xs, [0, 25, 50, 75, 100])
        self.assertEqual(ys, [0, 25, 50])


class WindowTests(Base):
    def test_a_choice_that_makes_the_column_again(self):
        """The combo box chosen in is there until its own event is over (the program ended when 欄 became 列)."""
        w, s = self.w, self.s
        s.select_artboard(self.a)
        shots.settle()
        w.design.refresh()
        w.add_grid()
        shots.settle()
        w.design.refresh()
        box, there = w.design.fields["grid0:type"], []
        box.activated.connect(lambda _i: there.append(shiboken6.isValid(box)))       # (after the design's own handler)
        i = box.findData("rows") if box.findData("rows") >= 0 else (box.currentIndex() + 1) % box.count()
        box.setCurrentIndex(i)
        box.activated.emit(i)
        self.assertNotEqual(document.grids(s.level())[0]["type"], "columns")
        self.assertEqual(there, [True])
        self.assertIsNot(w.design.fields["grid0:type"], box)
        self.assertTrue(shiboken6.isValid(box))
        self.assertFalse(box.isVisible())

    def test_the_card_adds_edits_and_removes_them(self):
        w, s = self.w, self.s
        s.select_artboard(self.a)
        shots.settle()
        w.design.refresh()
        self.assertIn("grid_section", w.design.fields)
        w.add_grid()
        shots.settle()
        gs = document.grids(s.level())
        self.assertEqual([g["type"] for g in gs], ["columns"])
        w.design.set_value("grid0:count", 12)
        w.design.set_value("grid0:gutter", 24)
        w.set_grid(0, "align", "center")
        w.set_grid(0, "width", 60)
        g = document.grids(s.level())[0]
        self.assertEqual((g["count"], g["gutter"], g["align"], g["width"]), (12, 24, "center", 60))
        w.design.refresh()
        self.assertIn("grid0:offset", w.design.fields)
        xs, _ys = w.canvas.grid_snap()
        self.assertEqual(len(xs), 24)
        self.assertTrue(set(xs) <= set(w.preview._extra_targets()[0]))
        w.set_layout_grids(False)
        self.assertIsNone(w.canvas.grid_snap())
        self.shot()                                                        # (drawn hidden: no error)
        w.set_layout_grids(True)
        self.shot()
        w.add_grid()
        w.remove_grid(0)
        self.assertEqual([g["type"] for g in document.grids(s.level())], ["rows"])
        s.undo()
        self.assertEqual(len(document.grids(s.level())), 2)

    def test_they_come_back_from_the_file(self):
        w, s = self.w, self.s
        s.select_artboard(self.a)
        w.add_grid()
        w.set_grid(0, "count", 7)
        d = tempfile.mkdtemp(prefix="kd-grids-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        path = os.path.join(d, "g.kdesign")
        kdesign.write(path, s.root, preview=False)
        root = kdesign.read(path)[0]
        lvl = root["compounds"][self.a]
        self.assertEqual(document.grids(lvl)[0]["count"], 7)


if __name__ == "__main__":
    unittest.main()
