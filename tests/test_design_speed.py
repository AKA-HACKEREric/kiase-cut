"""What keeps a canvas with many layers quick (KiaseDesign, kiasecut/ui/canvas.py, ui/layers.py): the layer list makes
again only the rows that changed, a StaticFrameSource draws nothing again when nothing it draws changed and, while
clips are dragged, keeps the layers below and above them; a drag's values copy only the clips dragged."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project, render  # noqa: E402
from kiasecut.session import OPEN_PREFIX, Session  # noqa: E402
from kiasecut.ui import canvas  # noqa: E402
from kiasecut.ui.layers import LayerPanel  # noqa: E402

APP = QApplication.instance() or QApplication([])


def doc(n=6):
    """A static compound (640×360) with n texts, one a track each, opened by itself."""
    p = project.new()
    kid = edit.add_compound(p, static=True, size=(640, 360))
    s = Session(p, [OPEN_PREFIX + kid])
    ids = []
    for i in range(n):
        c = s.apply("文字", lambda lvl, i=i: edit.add_text(lvl, 0, f"layer {i}", style={"size": 12.0}))
        s.apply("移動", lambda lvl, cid=c["id"], i=i: edit.set_param(lvl, cid, "transform", "x", -0.6 + 0.25 * i))
        ids.append(c["id"])
    return s, ids


def pixels(img):
    return render.image_to_array(img).astype(int)


class LayerListTests(unittest.TestCase):
    def setUp(self):
        self.s, self.ids = doc()
        self.lp = LayerPanel()
        self.lp.thumb = None

    def rows(self):
        lst = self.lp.list
        return [lst.itemWidget(lst.item(i)) for i in range(lst.count())]

    def test_a_pick_makes_no_row_again(self):
        self.lp.set_layers(self.s.container(), set(), None)
        before = self.rows()
        self.lp.set_layers(self.s.container(), {self.ids[2]}, self.ids[2])
        self.assertEqual([id(r) for r in self.rows()], [id(r) for r in before])
        picked = [it.data(0x0100) for it in self.lp.list.selectedItems()]
        self.assertEqual(picked, [self.ids[2]])
        self.assertEqual(self.lp.list.currentItem().data(0x0100), self.ids[2])
        self.lp.set_layers(self.s.container(), set(), None)
        self.assertEqual(self.lp.list.selectedItems(), [])

    def test_an_edit_makes_its_own_row_again(self):
        self.lp.set_layers(self.s.container(), set(), None)
        before = self.rows()
        self.s.apply("改名", lambda lvl: edit.rename_clip(lvl, self.ids[1], "renamed"))
        self.lp.set_layers(self.s.container(), set(), None)
        after = self.rows()
        changed = [i for i, (a, b) in enumerate(zip(before, after)) if a is not b]
        self.assertEqual(len(changed), 1)
        self.assertEqual(after[changed[0]].name.text(), "renamed")

    def test_a_new_layer_fills_the_list_again(self):
        self.lp.set_layers(self.s.container(), set(), None)
        self.s.apply("文字", lambda lvl: edit.add_text(lvl, 0, "new"))
        self.lp.set_layers(self.s.container(), set(), None)
        self.assertEqual(self.lp.list.count(), len(self.ids) + 1)
        self.assertTrue(all(r is not None for r in self.rows()))


class LazyRowTests(unittest.TestCase):
    """More layers than LAZY_ROWS: a row is made once it comes in sight (2000 rows took 2.4 s to open)."""

    def setUp(self):
        from kiasecut.ui import layers
        self.layers = layers
        self.s, self.ids = doc(layers.LAZY_ROWS + 60)
        self.lp = LayerPanel()
        self.lp.thumb = None
        self.lp.resize(320, 400)
        self.lp.show()
        self.addCleanup(self.lp.close)
        self.lp.set_layers(self.s.container(), set(), None)
        APP.processEvents()

    def made(self):
        lst = self.lp.list
        return [i for i in range(lst.count()) if lst.itemWidget(lst.item(i)) is not None]

    def test_only_the_rows_in_sight_are_made(self):
        made = self.made()
        self.assertIn(0, made)
        self.assertLess(len(made), 120)
        self.assertEqual(self.lp.list.item(self.lp.list.count() - 1).data(self.layers.NAME), "layer 0")
        got = []
        self.lp.rowsMade.connect(lambda: got.append(1))
        self.lp.list.scrollToBottom()
        APP.processEvents()
        self.assertIn(self.lp.list.count() - 1, self.made())
        self.assertTrue(got)

    def test_the_rows_round_what_is_in_sight_are_made_when_idle(self):
        import time
        lst, L = self.lp.list, self.layers
        before = set(self.made())
        lst.scrollToItem(lst.item(lst.count() // 2), lst.ScrollHint.PositionAtTop)
        self.lp._make_rows()
        seen = lst.viewport().height() // (L.THUMB_H + 6 + 2 * lst.spacing()) + 1
        near = sorted(set(self.made()) - before)
        self.assertTrue(near)
        self.assertLessEqual(len(near), seen + 2 * L.ROWS_NOW + 1)           # (at once: those in sight and a few more)
        self.assertTrue(self.lp._around)
        end = time.monotonic() + 3
        while (self.lp._around or self.lp._around_timer.isActive()) and time.monotonic() < end:
            APP.processEvents()
        far = sorted(set(self.made()) - before)
        self.assertGreaterEqual(len(far), len(near) + 2 * (L.ROWS_AROUND - L.ROWS_NOW) - 2)   # (the others: once idle)
        self.assertEqual(far, list(range(far[0], far[-1] + 1)))

    def test_a_new_thumbnail_keeps_the_row(self):
        from PySide6.QtGui import QPixmap
        lst = self.lp.list
        row = lst.itemWidget(lst.item(0))
        cid = lst.item(0).data(self.layers.ROLE)
        new = QPixmap(8, 8)
        self.lp.thumb = lambda c, level: new
        self.lp.remake_row(cid)
        self.assertIs(lst.itemWidget(lst.item(0)), row)                      # (the row as it was, its picture the new one)
        self.assertEqual(row.pic.pixmap().cacheKey(), new.cacheKey())

    def test_a_row_asked_for_is_made(self):
        lst = self.lp.list
        it = lst.item(lst.count() - 2)
        self.assertIsNone(lst.itemWidget(it))
        row = self.lp.row_of(it)
        self.assertIsNotNone(row)
        self.assertEqual(row.name.text(), "layer 1")

    def test_an_edit_out_of_sight_is_made_when_it_comes_in_sight(self):
        self.s.apply("改名", lambda lvl: edit.rename_clip(lvl, self.ids[0], "renamed"))
        self.lp.set_layers(self.s.container(), set(), None)
        lst = self.lp.list
        self.assertIsNone(lst.itemWidget(lst.item(lst.count() - 1)))
        self.assertEqual(self.lp.row_of(lst.item(lst.count() - 1)).name.text(), "renamed")


class FrameSourceTests(unittest.TestCase):
    def test_nothing_changed_nothing_drawn(self):
        s, ids = doc(2)
        src = canvas.StaticFrameSource(s.shown_view)
        a = src.picture(320)
        self.assertIs(src.picture(320), a)
        self.assertIsNot(src.picture(400), a)                 # (another width)
        b = src.picture(400)
        s.apply("移動", lambda lvl: edit.set_param(lvl, ids[0], "transform", "y", 0.3))
        self.assertIsNot(src.picture(400), b)
        c = src.picture(400)
        src.forget()
        self.assertIsNot(src.picture(400), c)

    def test_a_drag_draws_what_the_whole_does(self):
        s, ids = doc()
        for cid in (ids[0], ids[3], ids[-1]):
            s.set_live(({cid: {"x": 0.05, "y": -0.2}},))
            split = canvas.StaticFrameSource(s.shown_view, moving=s.live_ids)
            whole = canvas.StaticFrameSource(s.shown_view)
            self.assertTrue(canvas.separable(s.shown_view()))
            d = np.abs(pixels(split.picture(480)) - pixels(whole.picture(480)))
            self.assertLessEqual(d.max(), 2, cid)
            s.set_live(None)

    def test_a_drag_keeps_the_layers_round_it(self):
        s, ids = doc()
        s.set_live(({ids[3]: {"x": 0.0}},))
        src = canvas.StaticFrameSource(s.shown_view, moving=s.live_ids)
        src.picture(480)
        parts = {k: v[1] for k, v in src._parts.items()}
        self.assertEqual(set(parts), {"below", "above"})
        s.set_live(({ids[3]: {"x": 0.1}},))
        src.picture(480)
        self.assertTrue(all(src._parts[k][1] is parts[k] for k in parts))

    def test_layers_that_read_others_are_drawn_whole(self):
        s, ids = doc(3)
        v = s.shown_view()
        self.assertTrue(canvas.separable(v))
        c = edit.find(s.container(), ids[0])[1]
        c["blend"] = "multiply"
        self.assertFalse(canvas.separable(s.shown_view()))
        c["blend"] = "normal"
        c["mask"] = {"kind": "track", "track_id": "t1"}
        self.assertFalse(canvas.separable(s.shown_view()))


class LiveCopyTests(unittest.TestCase):
    def test_only_the_dragged_clip_is_copied(self):
        s, ids = doc(4)
        lvl = s.container()
        s.set_live(({ids[1]: {"x": 0.5}},))
        v = s.shown_view()
        shown = {c["id"]: c for c in project.walk_clips(v["tracks"])}
        own = {c["id"]: c for c in project.walk_clips(lvl["tracks"])}
        self.assertEqual(shown[ids[1]]["transform"]["x"], 0.5)
        self.assertNotEqual(own[ids[1]]["transform"]["x"], 0.5)          # (the project itself is left alone)
        self.assertIs(shown[ids[0]], own[ids[0]])
        self.assertIs(shown[ids[2]], own[ids[2]])

    def test_a_clip_inside_a_group(self):
        s, ids = doc(4)
        root = s.proj
        edit.ROOTS.append(root)
        self.addCleanup(edit.ROOTS.pop)                  # (a clip inside a group is found through the root)
        g = s.apply("群組", lambda lvl: edit.make_group(root, lvl, [ids[1], ids[2]]))
        s.set_live(({ids[2]: {"x": 0.4}},))
        v = s.shown_view()
        shown = {c["id"]: c for c in project.walk_clips(v["tracks"])}
        own = {c["id"]: c for c in project.walk_clips(s.container()["tracks"])}
        self.assertEqual(shown[ids[2]]["transform"]["x"], 0.4)
        self.assertNotEqual(own[ids[2]]["transform"]["x"], 0.4)
        self.assertIsNot(shown[g["id"]], own[g["id"]])
        self.assertIs(shown[ids[1]], own[ids[1]])
        self.assertIs(shown[ids[0]], own[ids[0]])


if __name__ == "__main__":
    unittest.main()
