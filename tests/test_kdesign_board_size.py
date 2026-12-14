"""KiaseDesign's artboard size helpers: 把這個尺寸存成預設 keeps the size among the user's presets (the artboard's list and
the artboard tool's card offer it; the same button takes it out again), and 符合內容 makes the artboard as big as what its
layers cover, the layers staying where they are on the page (one undo step)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_kdesign_artboards import Base, named, on_page  # noqa: E402

from kiasecut import edit  # noqa: E402

from kiasedesign import document, options, prefs, shots  # noqa: E402


class SizeTests(Base):
    def setUp(self):
        prefs.own().remove(options.SIZES_KEY)
        self.addCleanup(lambda: prefs.own().remove(options.SIZES_KEY))
        super().setUp()

    def test_a_size_kept_as_a_preset_and_taken_out(self):
        w, s = self.w, self.s
        s.select_artboard(self.b)
        shots.settle()
        w.design.refresh()
        w.design.toggle_size_preset("我的手機")
        self.assertEqual(options.user_sizes(), [("我的手機", 393, 852)])
        box = w.design.fields["preset"]
        self.assertIn("我的手機  393 × 852", [box.itemText(i) for i in range(box.count())])
        self.assertEqual(w.design.fields["save_size"].toolTip(), "從預設移除這個尺寸")
        w.set_tool("artboard")
        shots.settle()
        w.design.refresh()
        self.assertIn("我的手機  393 × 852", [b.text() for b in w.design.fields["sizes"]])
        w.set_tool("select")
        s.select_artboard(self.b)
        w.design.refresh()
        w.design.toggle_size_preset()
        self.assertEqual(options.user_sizes(), [])

    def test_fit_to_content(self):
        w, s = self.w, self.s
        s.set_level(self.a)
        bg = named(self.root, self.a, "Background")
        s.apply("刪除", edit.delete_many, [bg["id"]])               # (the demo's background covers it all: fitted already)
        s.select_artboard(self.a)
        lvl = s.level()
        ids = [c["id"] for t in lvl["tracks"] for c in t["clips"]]
        was = {cid: on_page(self.root, self.a, cid) for cid in ids}
        size = (lvl["width"], lvl["height"])
        self.assertTrue(w.fit_artboard_to_content())
        for cid in ids:
            for u, v in zip(was[cid], on_page(self.root, self.a, cid)):
                self.assertAlmostEqual(u, v, delta=0.6)
        ext = document.extents(document.boxes(s.level()))
        self.assertAlmostEqual(ext[0], 0, delta=1)
        self.assertAlmostEqual(ext[1], 0, delta=1)
        s.undo()
        self.assertEqual((s.level()["width"], s.level()["height"]), size)


if __name__ == "__main__":
    unittest.main()
