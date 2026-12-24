"""自動排版 (kiasecut/autolayout.py; KiaseDesign's 自動佈局 card): a group lays its layers out in layer-list order - a row,
a column, rows that wrap - with a gap (or the room shared out), padding, alignment; a layer fixed, filling or absolute (a
background as big as the frame); a frame that hugs or is given its size; laid out again in place and stable; on copies for
an instance whose parameter makes a layer bigger - a component that hugs grows (a button widens with its words), drawn and
picked at the scale it had; nothing changes for what has no auto layout."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import autolayout, canvasgeo, components, edit, project  # noqa: E402
from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402

W, H = 1280, 840


def shapes(*sizes):
    """(root, level, group clip, [its shapes top first]) - a group of rectangles of these sizes, scattered."""
    root, kid = document.new((W, H))
    lvl = root["compounds"][kid]
    edit.ROOTS.append(root)
    try:
        made = [document._shape(root, lvl, "shape.rect", "#336699", "#000000", f"S{i}", -0.5 + 0.3 * i, 0.3 - 0.2 * i, w, h)
                for i, (w, h) in enumerate(sizes)]
        g = edit.make_group(root, lvl, [c["id"] for c in made])
    finally:
        edit.ROOTS.pop()
    project.link(root)
    top_first = [c for c in edit.layers(g)]
    return root, lvl, g, top_first


def ext(c):
    l, r, t, b = canvasgeo.Box(c, W, H, 0).extents()
    return round(l, 1), round(t, 1), round(r - l, 1), round(b - t, 1)


class LayoutTests(unittest.TestCase):
    def test_a_row_with_gap_padding_and_alignment_is_stable(self):
        _root, lvl, g, kids = shapes((100, 50), (80, 30), (60, 70))
        g["compound"]["auto_layout"] = {"dir": "row", "gap": 10, "pad": [5, 6, 7, 8], "align": ["start", "center"], "x": 100,
                                        "y": 200}
        self.assertTrue(autolayout.relayout(lvl))
        a, b, c = (ext(k) for k in kids)                       # (top first: left to right)
        self.assertEqual(a[0], 108.0)
        self.assertEqual(b[0], a[0] + a[2] + 10)
        self.assertEqual(c[0], b[0] + b[2] + 10)
        tallest = max(x[3] for x in (a, b, c))
        for x in (a, b, c):
            self.assertAlmostEqual(x[1] + x[3] / 2, 205 + tallest / 2, 1)     # (centred across)
        st = g["compound"]["auto_layout"]
        self.assertAlmostEqual(st["w"], 8 + a[2] + b[2] + c[2] + 20 + 6, 1)     # (it hugs)
        self.assertAlmostEqual(st["h"], 5 + tallest + 7, 1)
        self.assertFalse(autolayout.relayout(lvl))           # (laid out: nothing moves again)

    def test_a_level_that_hugs_laid_out_again_is_no_change(self):
        _root, lvl, g, kids = shapes((100, 50), (80, 30))
        lvl.update(component=True, auto_layout={"dir": "row", "gap": 10, "size": ["hug", "hug"]})
        autolayout.relayout(lvl)
        self.assertFalse(autolayout.relayout(lvl))           # (its own frame as before: nothing to lay out again)

    def test_a_column_and_wrap(self):
        _root, lvl, g, kids = shapes((100, 50), (100, 50), (100, 50))
        g["compound"]["auto_layout"] = {"dir": "column", "gap": 0, "x": 0, "y": 0}
        autolayout.relayout(lvl)
        self.assertEqual([ext(k)[1] for k in kids], [0.0, 50.0, 100.0])
        g["compound"]["auto_layout"] = {"dir": "wrap", "gap": 10, "x": 0, "y": 0, "w": 230, "size": ["fixed", "hug"]}
        autolayout.relayout(lvl)
        self.assertEqual([(ext(k)[0], ext(k)[1]) for k in kids], [(0.0, 0.0), (110.0, 0.0), (0.0, 60.0)])

    def test_spread_fill_and_an_absolute_background(self):
        _root, lvl, g, kids = shapes((100, 50), (100, 50), (40, 40))
        g["compound"]["auto_layout"] = {"dir": "row", "gap": 0, "spread": True, "x": 0, "y": 0, "w": 500, "h": 100,
                                        "size": ["fixed", "fixed"]}
        kids[2]["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        autolayout.relayout(lvl)
        self.assertEqual(ext(kids[0])[0], 0.0)
        self.assertEqual(ext(kids[1])[0] + ext(kids[1])[2], 500.0)     # (the room shared out: the last at the end)
        self.assertEqual(ext(kids[2]), (0.0, 0.0, 500.0, 100.0))        # (as big as the frame)
        g["compound"]["auto_layout"]["spread"] = False
        kids[1]["layout"] = {"w": "fill"}
        autolayout.relayout(lvl)
        self.assertEqual(ext(kids[1])[2], 460.0)                        # (fills what is left: 500 less the 40 of the first)

    def test_a_keyframed_position_stays_and_nothing_else_is_touched(self):
        root, lvl, g, kids = shapes((100, 50), (80, 30))
        edit.set_param(lvl, kids[1]["id"], "transform", "x", 0.1)
        edit.toggle_key(lvl, kids[1]["id"], "transform", "x", 0)
        before = project.dumps(root)
        self.assertFalse(autolayout.has(lvl["tracks"]))
        self.assertFalse(autolayout.relayout(lvl))
        self.assertEqual(project.dumps(root), before)
        g["compound"]["auto_layout"] = {"dir": "row", "x": 0, "y": 0}
        autolayout.relayout(lvl)
        self.assertTrue(isinstance(kids[1]["transform"]["x"], dict))

    def test_a_group_is_as_big_as_its_layers(self):
        """A group among the layers takes the room of what is in it, not of the whole canvas."""
        root, lvl, g, kids = shapes((100, 50), (80, 30), (60, 70))
        edit.ROOTS.append(root)
        try:
            lone = document._shape(root, lvl, "shape.rect", "#336699", "#000000", "X", 0.2, 0.1, 200, 40)
            inner = edit.make_group(root, lvl, [lone["id"]])
            outer = edit.make_group(root, lvl, [inner["id"], document._shape(root, lvl, "shape.rect", "#336699", "#000000", "Y", 0, 0, 50, 50)["id"]])
        finally:
            edit.ROOTS.pop()
        project.link(root)
        outer["compound"]["auto_layout"] = {"dir": "row", "gap": 10, "x": 100, "y": 200}
        autolayout.relayout(lvl)
        boxes = {b.clip["id"]: b for b in document.boxes({"width": W, "height": H, "tracks": outer["tracks"]})}
        l, r, t, b = boxes[inner["id"]].extents()
        self.assertEqual((round(r - l), round(b - t)), (200, 40))
        self.assertEqual(sorted(round(x.extents()[0]) for x in boxes.values()), [100, 100 + 50 + 10])
        self.assertEqual(round(outer["compound"]["auto_layout"]["w"]), 260)
        self.assertFalse(autolayout.relayout(lvl))

    def test_laid_out_works_on_copies(self):
        root, lvl, g, kids = shapes((100, 50), (80, 30))
        g["compound"]["auto_layout"] = {"dir": "row", "x": 0, "y": 0}
        before = project.dumps(root)
        comp = {"width": W, "height": H, "tracks": lvl["tracks"]}
        tracks, size = autolayout.laid_out(comp, lvl["tracks"], 0)
        self.assertIsNot(tracks, lvl["tracks"])
        self.assertIsNone(size)
        self.assertEqual(project.dumps(root), before)


class ButtonTests(unittest.TestCase):
    """A component that hugs: its words a parameter, its background absolute and filling - a button."""

    def setUp(self):
        self.w = w = DesignWindow(*document.demo())
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        s = w.session
        by = {project.clip_name(c): c["id"] for c in project.walk_clips(s.level()["tracks"])}
        s.select({by["Rectangle"], by["Title"]}, by["Rectangle"])
        self.kid = w.create_component()
        self.inst = s.selected_clips()[0]["id"]
        s.edit_component(self.kid)
        comp = s.root["compounds"][self.kid]
        self.rect = next(c for c in project.walk_clips(comp["tracks"]) if project.clip_name(c) == "Rectangle")
        self.title = next(c for c in project.walk_clips(comp["tracks"]) if project.clip_name(c) == "Title")
        s.select_artboard()
        w.add_layout()
        for i, v in enumerate((20, 40, 20, 40)):
            w.set_layout(f"pad:{i}", v)
        s.select({self.rect["id"]}, self.rect["id"])
        for k, v in (("absolute", True), ("w", "fill"), ("h", "fill")):
            w.set_child_layout(k, v)
        s.root_edit("p", lambda root: edit.add_param(root, self.kid, "text", "標題", [[self.title["id"], "content"]]) and True)
        s.leave_component()
        shots.settle()

    def test_the_component_hugs_and_an_instance_grows_with_its_words(self):
        s = self.w.session
        comp = s.root["compounds"][self.kid]
        tw = canvasgeo.Box(self.title, comp["width"], comp["height"], 0).extents()
        self.assertAlmostEqual(comp["width"], (tw[1] - tw[0]) + 80, delta=1.5)     # (its words and the padding)
        self.assertAlmostEqual(self.rect["asset"]["w"], comp["width"], delta=1.5)    # (the background fills it)
        lvl = s.level()
        inst = edit.find(lvl, self.inst)[1]
        before = canvasgeo.base_size(inst, lvl["width"], lvl["height"], 0)
        s.select({self.inst}, self.inst)
        self.w.set_instance_param(components.params(comp)[0]["id"], "KiaseDesign, and more words")
        inst = edit.find(lvl, self.inst)[1]
        got = components.content(inst, 0)
        self.assertGreater(got["width"], comp["width"] + 100)
        self.assertEqual(got["fit_as"], (comp["width"], comp["height"]))
        after = canvasgeo.base_size(inst, lvl["width"], lvl["height"], 0)
        self.assertGreater(after[0], before[0] + 100)                                # (picked as big as it is drawn)
        self.assertAlmostEqual(after[1], before[1], delta=0.5)
        self.w.undo()
        lvl = s.level()                                                              # (an undo puts new objects in)
        self.assertEqual(canvasgeo.base_size(edit.find(lvl, self.inst)[1], lvl["width"], lvl["height"], 0), before)

    def test_it_stays_as_big_while_it_plays(self):
        """A static component's layers last one frame: the frames after the first are laid out as that one is."""
        s = self.w.session
        s.select({self.inst}, self.inst)
        self.w.set_instance_param(components.params(s.root["compounds"][self.kid])[0]["id"], "KiaseDesign, and more words")
        inst = edit.find(s.level(), self.inst)[1]
        first = components.content(inst, 0)
        for c in (inst, dict(inst, static_live=True)):
            for t in (33_334, 500_000, 3_000_000):
                got = components.content(c, t)
                self.assertEqual((got["width"], got["height"]), (first["width"], first["height"]))

    def test_an_instance_that_grows_keeps_its_words_their_size(self):
        """Taller (three lines): the canvas grows both ways, the words stay as big in px as in the component."""
        s = self.w.session
        comp = s.root["compounds"][self.kid]
        lvl = s.level()
        s.select({self.inst}, self.inst)
        words = "one\ntwo\nthree"
        self.w.set_instance_param(components.params(comp)[0]["id"], words)
        inst = edit.find(lvl, self.inst)[1]
        got = components.content(inst, 0)
        self.assertGreater(got["height"], comp["height"] + 20)
        drawn = next(c for c in project.walk_clips(got["tracks"]) if c["id"] == self.title["id"])
        alone = dict(self.title, text=dict(self.title["text"], content=words))
        a = canvasgeo.Box(drawn, got["width"], got["height"], 0).extents()
        b = canvasgeo.Box(alone, comp["width"], comp["height"], 0).extents()
        self.assertAlmostEqual(a[3] - a[2], b[3] - b[2], delta=1.0)                # (as tall in px: not scaled with the canvas)
        self.assertAlmostEqual(a[1] - a[0], b[1] - b[0], delta=1.0)


if __name__ == "__main__":
    unittest.main()
