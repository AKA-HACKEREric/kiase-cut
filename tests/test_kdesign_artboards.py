"""KiaseDesign's artboards (畫板): a page shows every artboard at its own place and what lies on the pasteboard; an
artboard is made (the tool's drag, a common size), picked by its name, moved by it, sized by its handles or W / H, renamed,
copied, deleted, put in another order; a click works in the artboard under it, a layer dragged onto another artboard (or
off them all) moves there, in place, with its id; the layer list has the artboards as its top level; 匯出 writes the picked
one or each of them, never the pasteboard; all of it comes back from a .kdesign."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project, render  # noqa: E402
from kiasedesign import canvas, document, kdesign, shots  # noqa: E402
from kiasedesign.window import AB, DesignWindow  # noqa: E402

CTRL = Qt.ControlModifier


def mouse(pv, kind, pos, mods=Qt.NoModifier):
    """A mouse event at widget point pos, through the preview's event filters (the canvas's own, the tools')."""
    pos = QPointF(pos)
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, pos, pv.mapToGlobal(pos), Qt.NoButton if kind == "move" else Qt.LeftButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    QApplication.sendEvent(pv, e)


def click(pv, pos, mods=Qt.NoModifier):
    mouse(pv, "press", pos, mods)
    mouse(pv, "release", pos, mods)


def drag(pv, a, b, mods=Qt.NoModifier, steps=6):
    a, b = QPointF(a), QPointF(b)
    mouse(pv, "press", a)
    for i in range(1, steps + 1):
        mouse(pv, "move", a + (b - a) * (i / steps), mods)
    mouse(pv, "release", b, mods)


def named(root, kid, name):
    return next(c for c in project.walk_clips(root["compounds"][kid]["tracks"]) if c.get("name") == name)


def on_page(root, kid, cid):
    """(left, top, right, bottom) of layer cid of level kid on its page, and its size."""
    ext = document.extents([b for b in document.boxes(root["compounds"][kid]) if b.clip["id"] == cid])
    x, y = document.origin(root, kid)
    return (ext[0] + x, ext[1] + y, ext[2] + x, ext[3] + y)


def layer_ids(w):
    lst = w.layers.list
    return [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-artboards-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.w = w = DesignWindow(*document.demo())
        w.resize(1600, 960)
        w.show()
        shots.settle(10)
        self.addCleanup(self.close)
        s = w.session
        self.a = s.kid                                   # 畫板 1 1280 x 840: the demo's layers
        self.b = s.add_artboard((393, 852))              # 畫板 2, right of it
        self.c = s.add_artboard((1080, 1080))            # 畫板 3, right of that
        s.set_level(self.a)
        w.fit_all()
        shots.settle()
        w.canvas.redraw()

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    @property
    def s(self):
        return self.w.session

    @property
    def root(self):
        return self.w.session.root

    def at(self, kid, fx=0.5, fy=0.5):
        """The widget point at (fx, fy) of level kid."""
        r = self.w.canvas.board_rect(kid)
        return QPointF(r.x() + r.width() * fx, r.y() + r.height() * fy)

    def shot(self):
        self.w.canvas.redraw()
        shots.settle(3)
        return self.w.preview.grab().toImage()

    def rects(self):
        return {k: self.w.canvas.board_rect(k) for k in self.s.boards()}

    def assert_same_rects(self, was, tol=0.75):
        now = self.rects()
        for k, r in was.items():
            if k in now:
                for u, v in zip(r.getRect(), now[k].getRect()):
                    self.assertAlmostEqual(u, v, delta=tol, msg="an artboard moved on the screen")


class ModelTests(unittest.TestCase):
    """document.py: the page's artboards without a window."""

    def setUp(self):
        self.root, self.a = document.demo()
        self.page = document.pages(self.root)[0]
        edit.ROOTS.append(self.root)
        self.addCleanup(edit.ROOTS.pop)

    def picture(self, kid):
        return render.image_to_array(document.picture(self.root, kid)).astype(int)

    def test_a_new_artboard_covers_no_other_and_is_named_by_number(self):
        made = [document.new_artboard(self.root, self.page, size) for size in ((393, 852), (1080, 1080), (595, 842))]
        rects = [QRectF(*document.rect_of(self.root, k)) for k in [self.a] + made]
        for i, r in enumerate(rects):
            for q in rects[i + 1:]:
                self.assertFalse(r.intersects(q))
        self.assertEqual([self.root["compounds"][k]["name"] for k in made], ["畫板 2", "畫板 3", "畫板 4"])
        self.assertEqual(document.artboard_ids(self.root, self.page), [self.a] + made)      # (the new one on top)
        document.delete_artboard(self.root, made[0])
        again = document.new_artboard(self.root, self.page, (100, 100))
        self.assertEqual(self.root["compounds"][again]["name"], "畫板 5")                 # (a number no other has, counting on)
        self.assertEqual(document.artboard_at(self.root, self.page, 10, 10), self.a)
        self.assertIsNone(document.artboard_at(self.root, self.page, -5, 10))

    def test_resizing_keeps_the_layers_where_they_are_and_as_big(self):
        before = self.picture(self.a)
        was = {c["id"]: on_page(self.root, self.a, c["id"]) for c in edit.layers(self.root["compounds"][self.a])}
        document.resize_artboard(self.root, self.a, (1600, 1000))            # (the right and the bottom edge move)
        self.assertEqual(document.rect_of(self.root, self.a), (0, 0, 1600, 1000))
        for cid, r in was.items():
            for u, v in zip(r, on_page(self.root, self.a, cid)):
                self.assertAlmostEqual(u, v, delta=0.01)
        after = self.picture(self.a)
        differs = abs(after[:840, :1280] - before).max(axis=2) > 2           # (the text is drawn anew: its edges a level or two off)
        self.assertLess(differs.mean(), 0.01, "the same picture where the artboard was")
        self.assertFalse(differs[200:].any())
        document.resize_artboard(self.root, self.a, (1000, 700), at=(-200, -100))    # (the left and the top edge too)
        self.assertEqual(document.rect_of(self.root, self.a), (-200, -100, 1000, 700))
        for cid, r in was.items():
            for u, v in zip(r, on_page(self.root, self.a, cid)):
                self.assertAlmostEqual(u, v, delta=0.01)
        cut = self.picture(self.a)
        self.assertFalse((abs(cut[300:700, 200:1000] - before[200:600, :800]).max(axis=2) > 2).any())

    def test_layers_moved_to_another_artboard_stay_in_place_with_their_ids(self):
        b = document.new_artboard(self.root, self.page, (393, 852))
        ids = [named(self.root, self.a, n)["id"] for n in ("Title", "Group", "Rectangle")]
        was = {cid: on_page(self.root, self.a, cid) for cid in ids}
        document.move_layers(self.root, self.page, self.a, ids, b)
        lvl = self.root["compounds"][b]
        self.assertEqual({c["id"] for c in edit.layers(lvl)}, set(ids))
        order = [c["id"] for c in edit.layers(lvl)]
        self.assertLess(order.index(ids[1]), order.index(ids[0]))                # (Group stays over Title as it was)
        for cid in ids:
            self.assertEqual(document.level_of(self.root, self.page, cid), b)
            for u, v in zip(was[cid], on_page(self.root, b, cid)):
                self.assertAlmostEqual(u, v, delta=0.05, msg="a text, a group and a shape: where they were, as big")
        self.assertTrue(all(len(t["clips"]) <= 1 for t in lvl["tracks"]))                # (a layer a track, as a static level's are)
        pb = document.move_layers(self.root, self.page, b, ids[:1], None)        # (off every artboard: the pasteboard, made)
        self.assertEqual(self.page["pasteboard"], pb)
        for u, v in zip(was[ids[0]], on_page(self.root, pb, ids[0])):
            self.assertAlmostEqual(u, v, delta=0.05)

    def test_a_copy_has_layers_of_its_own_and_looks_the_same(self):
        self.root["compounds"][self.a].update(design_fill="#203040", design_clip=False)
        new = document.duplicate_artboard(self.root, self.a)
        src, dst = self.root["compounds"][self.a], self.root["compounds"][new]
        self.assertEqual((dst["width"], dst["height"], dst["design_fill"], dst["design_clip"]), (1280, 840, "#203040", False))
        self.assertEqual(dst["name"], "畫板 1 複本")
        self.assertEqual([c.get("name") for c in edit.layers(dst)], [c.get("name") for c in edit.layers(src)])
        a_ids = {c["id"] for c in project.walk_clips(src["tracks"])}
        b_ids = {c["id"] for c in project.walk_clips(dst["tracks"])}
        self.assertFalse(a_ids & b_ids)
        self.assertEqual(len(a_ids), len(b_ids))
        self.assertLessEqual(abs(self.picture(new) - self.picture(self.a)).max(), 1)
        self.assertFalse(QRectF(*document.rect_of(self.root, new)).intersects(QRectF(*document.rect_of(self.root, self.a))))
        edit.set_param(dst, named(self.root, new, "Star")["id"], "transform", "x", -0.9)      # (a group's content is its own)
        self.assertNotEqual(named(self.root, new, "Star")["transform"]["x"], named(self.root, self.a, "Star")["transform"]["x"])

    def test_the_last_artboard_can_go_and_the_order_names_them_all(self):
        b = document.new_artboard(self.root, self.page, (100, 100))
        c = document.new_artboard(self.root, self.page, (100, 100))
        document.order_artboards(self.root, self.page, [self.a, c, b])           # (top first)
        self.assertEqual(document.artboard_ids(self.root, self.page), [b, c, self.a])
        self.assertEqual(document.first_artboard(self.root), b)
        with self.assertRaises(edit.EditError):
            document.order_artboards(self.root, self.page, [self.a, c])
        document.delete_artboard(self.root, c)
        self.assertNotIn(c, self.root["compounds"])
        self.assertEqual(document.artboard_ids(self.root, self.page), [b, self.a])
        document.delete_artboard(self.root, b)
        document.delete_artboard(self.root, self.a)                              # (the last one too: the pasteboard stays)
        self.assertEqual(document.artboard_ids(self.root, self.page), [])
        self.assertEqual(document.first_level(self.root, self.page), document.pasteboard(self.root, self.page, False))


class CanvasTests(Base):
    def test_every_artboard_is_drawn_at_its_own_place_with_its_fill_and_its_clip(self):
        s, w = self.s, self.w
        comps = self.root["compounds"]
        comps[self.b].update(design_fill="#c02020")
        comps[self.c].update(design_fill_on=False)                        # (see-through: the workspace shows)
        s.set_level(self.b)
        w.add_shape("shape.rect", QRectF(250, 300, 250, 200))             # (hangs out of 畫板 2's right edge: 393 wide)
        over = s.primary
        s.set_level(self.a)
        w.fit_all()
        shots.settle()
        img = self.shot()
        rs = self.rects()
        self.assertLess(rs[self.a].right(), rs[self.b].left())
        self.assertLess(rs[self.b].right(), rs[self.c].left())
        surround = img.pixelColor(5, img.height() - 5)
        self.assertEqual(img.pixelColor(self.at(self.b, 0.5, 0.1).toPoint()), QColor("#c02020"))
        self.assertEqual(img.pixelColor(self.at(self.c).toPoint()), surround)
        self.assertEqual(img.pixelColor(self.at(self.a, 0.02, 0.02).toPoint()), QColor("#f4f1ea"))     # (the demo's background)
        shape = QColor("#7a7aff")
        inside = w.canvas.to_widget(1380 + 340, 400).toPoint()
        outside = w.canvas.to_widget(1380 + 393 + 60, 400).toPoint()
        self.assertEqual(img.pixelColor(inside), shape)
        self.assertEqual(img.pixelColor(outside), surround, "剪輯內容: what lies outside the artboard is cut off")
        s.set_level(self.b)
        s.select_artboard()
        w.design.set_value("clip_content", False)
        s.set_level(self.a)
        img = self.shot()
        self.assertEqual(img.pixelColor(outside), shape, "each artboard has its own 剪輯內容")
        self.assertEqual(document.level_of(self.root, s.page, over), self.b)
        for kid in s.boards():                                            # (名稱＋尺寸 above the top left corner)
            lr, br = w.canvas.label_rect(kid), w.canvas.board_rect(kid)
            self.assertAlmostEqual(lr.left(), br.left(), delta=0.01)
            self.assertLessEqual(lr.bottom(), br.top())
        self.assertEqual(w.canvas.label_text(self.b), "畫板 2  393×852")

    def test_fit_shows_every_artboard_and_only_those_in_view_are_drawn(self):
        w = self.w
        vis = w.visible_rect()
        for r in self.rects().values():
            self.assertTrue(vis.adjusted(-1, -1, 1, 1).contains(r), "符合: all the artboards between the cards")
        pics = w.canvas.pictures
        self.assertEqual(set(pics.pics), {self.b, self.c})                # (the open one is the Preview's own picture)
        w.zoom_percent(400)                                               # (far into 畫板 1: the others are off the screen)
        shots.settle()
        self.assertIsNone(pics.plan(self.b))
        self.assertIsNone(pics.plan(self.c))
        n = pics.drawn
        w.canvas.redraw()
        QTest.qWait(canvas.SETTLE_MS + 80)
        shots.settle()
        self.assertEqual(pics.drawn, n, "an artboard out of view is not drawn")
        w.fit_all()
        QTest.qWait(canvas.SETTLE_MS + 80)
        shots.settle(6)
        self.assertEqual(pics.drawn, n + 2, "back in view: each drawn once")
        n = pics.drawn
        pv = w.preview
        pv.pan += QPointF(40, 25)                                         # (a pan: the same pictures, moved)
        pv.view_changed()
        QTest.qWait(canvas.SETTLE_MS + 80)
        shots.settle(6)
        self.assertEqual(pics.drawn, n)
        self.s.select({named(self.root, self.a, "Ellipse")["id"]})        # (a pick draws none of them again)
        shots.settle(4)
        self.assertEqual(pics.drawn, n)

    def test_a_click_works_in_the_artboard_under_it_and_the_page_stays_put(self):
        s, w = self.s, self.w
        pv = w.preview
        s.set_level(self.c)
        w.add_shape("shape.circle", QRectF(400, 400, 300, 300))
        ball = s.primary
        s.set_level(self.a)
        shots.settle()
        was = self.rects()
        click(pv, self.at(self.c))                                        # (on the circle in 畫板 3)
        shots.settle()
        self.assertEqual((s.kid, s.selected_ids), (self.c, {ball}))
        self.assert_same_rects(was)
        self.assertEqual((pv.W, pv.H), (1080, 1080))
        ell = named(self.root, self.a, "Ellipse")
        b = next(b for b in document.boxes(self.root["compounds"][self.a]) if b.clip["id"] == ell["id"])
        click(pv, w.canvas.to_widget(b.cx, b.cy))                         # (back on 畫板 1's ellipse)
        self.assertEqual((s.kid, s.selected_ids), (self.a, {ell["id"]}))
        self.assert_same_rects(was)
        click(pv, self.at(self.b))                                        # (an empty artboard: it is the open one, nothing picked)
        self.assertEqual((s.kid, s.selected_ids), (self.b, set()))
        click(pv, QPointF(self.at(self.a).x(), self.at(self.a, 0.5, 1.0).y() + 60))     # (outside them all: nothing changes)
        self.assertEqual((s.kid, s.selected_ids), (self.b, set()))
        self.assertIsNone(s.page.get("pasteboard"))
        for percent in (25, 300):                                         # (zoomed out and in: the same zoom whichever is open)
            w.zoom_percent(percent)
            s.set_level(self.a)
            z = pv.zoom_percent()
            s.set_level(self.b)
            self.assertAlmostEqual(pv.zoom_percent(), z, delta=z * 1e-6)

    def test_a_layer_dragged_onto_another_artboard_moves_there_in_one_undo_step(self):
        s, w = self.s, self.w
        pv = w.preview
        ell = named(self.root, self.a, "Ellipse")["id"]
        box = next(b for b in document.boxes(self.root["compounds"][self.a]) if b.clip["id"] == ell)
        start = w.canvas.to_widget(box.cx, box.cy)
        n_undo = len(s.history.undo_stack)
        was = self.rects()
        drag(pv, start, self.at(self.c, 0.4, 0.5), CTRL)
        shots.settle()
        self.assertEqual(document.level_of(self.root, s.page, ell), self.c, "it lands on 畫板 3: it is 畫板 3's layer")
        self.assertEqual((s.kid, s.selected_ids), (self.c, {ell}))
        self.assertEqual(len(s.history.undo_stack), n_undo + 1)
        l, t, r, b = on_page(self.root, self.c, ell)
        mid = w.canvas.to_widget((l + r) / 2, (t + b) / 2)
        want = self.at(self.c, 0.4, 0.5)
        self.assertAlmostEqual(mid.x(), want.x(), delta=1.5)
        self.assertAlmostEqual(mid.y(), want.y(), delta=1.5)
        self.assertAlmostEqual(r - l, 220, delta=0.1)                     # (as big as it was)
        self.assert_same_rects(was)
        img = self.shot()
        self.assertEqual(img.pixelColor((want + QPointF(14, 9)).toPoint()), QColor("#e8a33d"))       # (beside its centre mark)
        s.undo()
        self.assertEqual(document.level_of(self.root, s.page, ell), self.a)
        self.assertEqual(len(s.history.undo_stack), n_undo)
        s.redo()
        self.assertEqual(document.level_of(self.root, s.page, ell), self.c)
        s.set_level(self.c)
        s.select({ell})
        shots.settle()
        l, t, r, b = on_page(self.root, self.c, ell)
        off = QPointF(self.at(self.b).x(), self.at(self.b, 0.5, 1.0).y() + 70)       # (under 畫板 2: outside them all)
        drag(pv, w.canvas.to_widget((l + r) / 2, (t + b) / 2), off, CTRL)
        pb = s.page.get("pasteboard")
        self.assertIsNotNone(pb, "off every artboard: the pasteboard")
        self.assertEqual(document.level_of(self.root, s.page, ell), pb)
        self.assertEqual((s.kid, s.selected_ids), (pb, {ell}))
        self.assertEqual(self.shot().pixelColor((off + QPointF(14, 9)).toPoint()), QColor("#e8a33d"))
        l, t, r, b = on_page(self.root, pb, ell)
        drag(pv, w.canvas.to_widget((l + r) / 2, (t + b) / 2), self.at(self.b), CTRL)      # (and back onto an artboard)
        self.assertEqual(document.level_of(self.root, s.page, ell), self.b)
        self.assertEqual(s.kid, self.b)

    def test_a_layer_dragged_out_of_a_clipped_artboard_stays_in_sight(self):
        s, w = self.s, self.w
        ell = named(self.root, self.a, "Ellipse")["id"]
        s.select({ell})
        gap = QPointF((self.at(self.a, 1.0).x() + self.at(self.b, 0.0).x()) / 2, self.at(self.a).y())
        x, y = w.canvas.to_page(gap)
        lvl = s.level()
        s.set_live(({ell: {"x": (x - 1280 / 2) / (1280 / 2), "y": (840 / 2 - y) / (840 / 2)}},))     # (as a drag shows it)
        w.canvas.source.draw()
        shots.settle(2)
        self.assertEqual(w.preview.grab().toImage().pixelColor((gap + QPointF(9, 6)).toPoint()), QColor("#e8a33d"))
        self.assertTrue(lvl.get("design_clip", True))
        s.set_live(None)

    def test_shapes_text_and_paths_land_on_the_artboard_they_are_drawn_on(self):
        s, w = self.s, self.w
        pv = w.preview
        w.set_tool("rect")
        drag(pv, self.at(self.c, 0.2, 0.2), self.at(self.c, 0.6, 0.5))    # (drawn over 畫板 3 while 畫板 1 is open)
        shots.settle()
        rect = s.primary
        self.assertEqual((s.kid, document.level_of(self.root, s.page, rect)), (self.c, self.c))
        l, t, r, b = on_page(self.root, self.c, rect)
        a, z = w.canvas.to_widget(l, t), w.canvas.to_widget(r, b)
        self.assertAlmostEqual(a.x(), self.at(self.c, 0.2, 0.2).x(), delta=2)
        self.assertAlmostEqual(z.y(), self.at(self.c, 0.6, 0.5).y(), delta=2)
        self.assertEqual(w.tool, "select")
        w.set_tool("text")
        click(pv, self.at(self.b, 0.5, 0.3))
        shots.settle()
        self.assertEqual(document.level_of(self.root, s.page, s.primary), self.b)
        w.set_tool("ellipse")
        below = QPointF(self.at(self.a).x(), self.at(self.a, 0.5, 1.0).y() + 40)
        drag(pv, below, below + QPointF(60, 40))                          # (outside them all: on the pasteboard)
        shots.settle()
        pb = s.page.get("pasteboard")
        self.assertEqual((s.kid, document.level_of(self.root, s.page, s.primary)), (pb, pb))
        n = len(s.history.undo_stack)
        s.undo()
        self.assertEqual(len(s.history.undo_stack), n - 1)
        self.assertIn(s.kid, s.boards())                                  # (the pasteboard it made is gone with it)
        w.on_pen_finished([{"nodes": [[1900, 100, 0, 0, 0, 0], [2100, 100, 0, 0, 0, 0], [2000, 300, 0, 0, 0, 0]], "closed": True}])
        self.assertEqual(document.level_of(self.root, s.page, s.primary), self.c)       # (page x 1900 + 畫板's own 0: on 畫板 3)


class ArtboardTests(Base):
    def test_the_artboard_tool_drags_one_out_and_a_common_size_makes_one(self):
        s, w = self.s, self.w
        pv = w.preview
        w.key_tool("artboard")
        self.assertEqual(w.tool, "artboard")
        self.assertEqual(w.design.kind, "tool")
        sizes = [b.text() for b in w.design.fields["sizes"]]
        for name in ("iPhone 15", "Desktop", "A4", "Instagram", "YouTube"):
            self.assertTrue(any(name in t for t in sizes), name)
        a = QPointF(self.at(self.a, 0.1).x(), self.at(self.a, 0.5, 1.0).y() + 30)
        z = a + QPointF(150, 100)
        n = len(s.boards())
        drag(pv, a, z)
        shots.settle()
        self.assertEqual(len(s.boards()), n + 1)
        new = s.boards()[-1]
        self.assertEqual((s.kid, s.artboard_selected, w.tool), (new, True, "select"))
        r = w.canvas.board_rect(new)
        for u, v in zip((r.left(), r.top(), r.right(), r.bottom()), (a.x(), a.y(), z.x(), z.y())):
            self.assertAlmostEqual(u, v, delta=1.5)
        self.assertEqual(self.root["compounds"][new]["name"], "畫板 4")
        s.undo()
        self.assertEqual(len(s.boards()), n)
        w.key_tool("artboard")
        click(pv, a)                                                      # (a click drags nothing out)
        self.assertEqual(len(s.boards()), n)
        btn = next(b for b in w.design.fields["sizes"] if "A4" in b.text())
        btn.click()
        shots.settle()
        new = s.boards()[-1]
        self.assertEqual(document.rect_of(self.root, new)[2:], (595, 842))
        rects = [QRectF(*document.rect_of(self.root, k)) for k in s.boards()]
        self.assertFalse(any(rects[-1].intersects(q) for q in rects[:-1]), "where it covers no other")
        self.assertTrue(w.visible_rect().adjusted(-1, -1, 1, 1).contains(w.canvas.board_rect(new)), "and in view")
        w.set_tool("artboard")
        w.design.set_value("new_w", 640)
        w.design.set_value("new_h", 480)
        w.design.fields["new_add"].click()
        self.assertEqual(document.rect_of(self.root, s.kid)[2:], (640, 480))

    def test_picked_and_moved_by_its_name(self):
        s, w = self.s, self.w
        pv = w.preview
        ell = named(self.root, self.a, "Ellipse")["id"]
        s.select({ell})
        label = w.canvas.label_rect(self.b).center()
        click(pv, label)
        shots.settle()
        self.assertEqual((s.kid, s.artboard_selected, s.selected_ids), (self.b, True, set()))
        self.assertEqual(w.design.kind, "artboard")
        self.assertEqual(round(w.design.fields["W"].value()), 393)
        self.assertEqual(round(w.design.fields["X"].value()), 1380)
        k = w.canvas.scale()
        was = w.canvas.board_rect(self.b)
        others = {q: r for q, r in self.rects().items() if q != self.b}
        drag(pv, label, label + QPointF(0, 120), CTRL)                    # (Ctrl: not settling on the others' lines)
        shots.settle()
        x, y, _w, _h = document.rect_of(self.root, self.b)
        self.assertEqual(x, 1380)
        self.assertAlmostEqual(y, 120 / k, delta=1.0)
        now = w.canvas.board_rect(self.b)
        self.assertAlmostEqual(now.top() - was.top(), 120, delta=1.0)
        self.assert_same_rects(others)
        s.undo()
        self.assertEqual(document.rect_of(self.root, self.b)[:2], (1380, 0))
        self.assert_same_rects(others)
        w.design.set_value("X", 1500)                                     # (the right panel's X / Y)
        w.design.set_value("Y", -40)
        self.assertEqual(document.rect_of(self.root, self.b)[:2], (1500, -40))
        self.assert_same_rects(others)
        click(pv, self.at(self.b))                                        # (a click elsewhere: the artboard is no longer picked)
        self.assertFalse(s.artboard_selected)

    def test_sized_by_its_handles_and_by_w_h_with_its_layers_staying_put(self):
        s, w = self.s, self.w
        pv = w.preview
        s.select_artboard(self.a)
        shots.settle()
        ell = named(self.root, self.a, "Ellipse")["id"]
        was = on_page(self.root, self.a, ell)
        k = w.canvas.scale()
        r = w.canvas.board_rect(self.a)
        others = {q: v for q, v in self.rects().items() if q != self.a}
        drag(pv, r.topLeft(), r.topLeft() + QPointF(-30, 20))             # (the top left handle)
        shots.settle()
        x, y, bw, bh = document.rect_of(self.root, self.a)
        self.assertAlmostEqual(x, -30 / k, delta=1.0)
        self.assertAlmostEqual(y, 20 / k, delta=1.0)
        self.assertAlmostEqual(bw, 1280 + 30 / k, delta=1.5)
        self.assertAlmostEqual(bh, 840 - 20 / k, delta=1.5)
        for u, v in zip(was, on_page(self.root, self.a, ell)):
            self.assertAlmostEqual(u, v, delta=0.01)
        self.assert_same_rects(others)
        self.assertEqual((pv.W, pv.H), (bw, bh))
        s.undo()
        self.assertEqual(document.rect_of(self.root, self.a), (0, 0, 1280, 840))
        r = w.canvas.board_rect(self.a)
        drag(pv, QPointF(r.right(), r.center().y()), QPointF(r.right() + 50, r.center().y() + 30))    # (the right edge's)
        self.assertEqual(document.rect_of(self.root, self.a)[:2], (0, 0))
        self.assertAlmostEqual(document.rect_of(self.root, self.a)[2], 1280 + 50 / k, delta=1.5)
        self.assertEqual(document.rect_of(self.root, self.a)[3], 840)
        w.design.set_value("W", 1000)
        w.design.set_value("H", 600)
        self.assertEqual(document.rect_of(self.root, self.a), (0, 0, 1000, 600))
        for u, v in zip(was, on_page(self.root, self.a, ell)):
            self.assertAlmostEqual(u, v, delta=0.01)
        w.design.set_value("preset", (1080, 1920))
        self.assertEqual(document.rect_of(self.root, self.a)[2:], (1080, 1920))
        w.design.set_value("landscape", True)
        self.assertEqual(document.rect_of(self.root, self.a)[2:], (1920, 1080))

    def test_renamed_on_the_canvas_and_in_the_layer_list(self):
        s, w = self.s, self.w
        pv = w.preview
        w.open_rail("layers")
        shots.settle()
        label = w.canvas.label_rect(self.b).center()
        for kind in ("press", "release", "double", "release"):
            mouse(pv, kind, label)
        ed = w.canvas.editor
        self.assertIsNotNone(ed, "a double-click on the name: a field over it")
        self.assertEqual(ed.text(), "畫板 2")
        self.assertIn("border-radius: 0", ed.styleSheet())
        ed.setText("手機")
        QTest.keyClick(ed, Qt.Key_Return)
        shots.settle()
        self.assertIsNone(w.canvas.editor)
        self.assertEqual(self.root["compounds"][self.b]["name"], "手機")
        self.assertEqual(w.canvas.label_text(self.b), "手機  393×852")
        for kind in ("press", "release", "double", "release"):
            mouse(pv, kind, w.canvas.label_rect(self.b).center())
        w.canvas.editor.setText("不要")
        QTest.keyClick(w.canvas.editor, Qt.Key_Escape)
        self.assertEqual(self.root["compounds"][self.b]["name"], "手機")
        ed = w.rename_row(AB + self.c)                                    # (the list's row double-clicked)
        ed.setText("海報")
        QTest.keyClick(ed, Qt.Key_Return)
        shots.settle()
        self.assertEqual(self.root["compounds"][self.c]["name"], "海報")
        ell = named(self.root, self.a, "Ellipse")["id"]
        ed = w.rename_row(ell)
        ed.setText("圓")
        QTest.keyClick(ed, Qt.Key_Return)
        self.assertEqual(named(self.root, self.a, "圓")["id"], ell)

    def test_copied_deleted_with_its_layers_and_put_in_another_order(self):
        s, w = self.s, self.w
        s.select_artboard(self.a)
        w.layer_action("copy")                                            # (Ctrl+D)
        shots.settle()
        new = s.kid
        self.assertNotIn(new, (self.a, self.b, self.c))
        self.assertEqual(s.boards(), [self.a, new, self.b, self.c])       # (right above the one it copies)
        self.assertTrue(s.artboard_selected)
        self.assertEqual(len(edit.layers(self.root["compounds"][new])), 6)
        img = self.shot()
        self.assertEqual(img.pixelColor(self.at(new, 0.02, 0.02).toPoint()), QColor("#f4f1ea"))
        n = len(s.history.undo_stack)
        w.layer_action("delete")                                          # (Delete)
        self.assertEqual(s.boards(), [self.a, self.b, self.c])
        self.assertNotIn(new, self.root["compounds"])
        self.assertEqual(len(s.history.undo_stack), n + 1)
        s.undo()
        self.assertEqual(s.boards(), [self.a, new, self.b, self.c])
        self.assertEqual(len(edit.layers(self.root["compounds"][new])), 6, "undo: the artboard and its layers are back")
        s.redo()
        s.select_artboard(self.a)
        w.layer_action("up")                                              # (Ctrl+])
        self.assertEqual(s.boards(), [self.b, self.a, self.c])
        w.layer_action("down")
        self.assertEqual(s.boards(), [self.a, self.b, self.c])
        for kid in (self.b, self.c):
            s.select_artboard(kid)
            w.layer_action("delete")
        s.select_artboard(self.a)
        w.layer_action("delete")                                          # (the last one goes too: the pasteboard is open)
        self.assertEqual(s.boards(), [])
        self.assertTrue(s.on_pasteboard())


class ManyArtboardsTests(Base):
    def test_shift_and_ctrl_click_pick_several_which_move_copy_and_delete_together(self):
        s, w = self.s, self.w
        pv = w.preview
        click(pv, w.canvas.label_rect(self.a).center())
        click(pv, w.canvas.label_rect(self.b).center(), Qt.ShiftModifier)
        click(pv, w.canvas.label_rect(self.c).center(), Qt.ControlModifier)
        shots.settle()
        self.assertEqual(sorted(s.picked_boards()), sorted([self.a, self.b, self.c]))
        self.assertEqual(w.canvas.handles(), [])                          # (no size handles while several are picked)
        click(pv, w.canvas.label_rect(self.c).center(), Qt.ShiftModifier)          # (picked already: not any more)
        self.assertEqual(sorted(s.picked_boards()), sorted([self.a, self.b]))
        was = {k: document.rect_of(self.root, k) for k in (self.a, self.b, self.c)}
        k = w.canvas.scale()
        a = w.canvas.label_rect(self.b).center()
        drag(pv, a, a + QPointF(100 * k, 50 * k))
        shots.settle()
        for kid in (self.a, self.b):
            x, y = document.rect_of(self.root, kid)[:2]
            self.assertEqual((x - was[kid][0], y - was[kid][1]), (100, 50))
        self.assertEqual(document.rect_of(self.root, self.c), was[self.c])
        s.undo()                                                           # (one step)
        self.assertEqual(document.rect_of(self.root, self.a), was[self.a])
        s.pick_boards([self.a, self.b], self.a)
        n = len(s.boards())
        w.artboard_action("copy")
        self.assertEqual(len(s.boards()), n + 2)
        self.assertEqual(len(s.picked_boards()), 2)
        w.artboard_action("delete")
        self.assertEqual(len(s.boards()), n)
        s.pick_boards(s.boards())
        w.artboard_action("delete")                                        # (all of them: a page may have none)
        self.assertEqual(len(s.boards()), 0)

    def test_a_click_on_one_of_several_picks_it_alone(self):
        s, w = self.s, self.w
        pv = w.preview
        s.pick_boards([self.a, self.b, self.c], self.a)
        click(pv, w.canvas.label_rect(self.b).center())
        self.assertEqual(s.picked_boards(), [self.b])

    def test_rows_of_the_list_pick_several(self):
        s, w = self.s, self.w
        w.layers_picked({AB + self.b, AB + self.c}, AB + self.c)
        self.assertEqual((s.kid, sorted(s.picked_boards())), (self.c, sorted([self.b, self.c])))
        s.select(())
        self.assertEqual(s.picked_boards(), [])


class LayerListTests(Base):
    def setUp(self):
        super().setUp()
        self.w.open_rail("layers")
        shots.settle()

    def test_the_artboards_are_the_top_level_with_their_layers_under_them(self):
        s, w = self.s, self.w
        from kiasecut.ui.layers import PARENT
        lst = w.layers.list
        ids = layer_ids(w)
        own = [c["id"] for c in edit.layers(self.root["compounds"][self.a])]
        self.assertEqual(ids, [AB + self.c, AB + self.b, AB + self.a] + own)      # (the top one first, as layers are)
        self.assertEqual([lst.item(i).data(PARENT) for i in range(lst.count())], ["", "", ""] + [AB + self.a] * 6)
        s.set_level(self.a)
        s.select({own[2]})
        below = QPointF(self.at(self.a).x(), self.at(self.a, 0.5, 1.0).y() + 60)
        x, y = w.canvas.to_page(below)
        self.assertIsNotNone(s.move_selection_to(None))                   # (onto the pasteboard)
        shots.settle()
        ids = layer_ids(w)
        self.assertEqual(ids[-1], own[2], "then the pasteboard's layers")
        self.assertEqual(lst.item(len(ids) - 1).data(PARENT), "")
        self.assertEqual(len(ids), 9)
        del x, y

    def test_picking_in_the_list_and_on_the_canvas_stay_in_step(self):
        s, w = self.s, self.w
        lst = w.layers.list
        s.set_level(self.c)
        w.add_shape("shape.circle", QRectF(400, 400, 300, 300))
        ball = s.primary
        s.set_level(self.a)
        shots.settle()
        ids = layer_ids(w)
        lst.clearSelection()
        lst.item(ids.index(AB + self.b)).setSelected(True)               # (an artboard's row: the artboard itself)
        shots.settle()
        self.assertEqual((s.kid, s.artboard_selected), (self.b, True))
        ids = layer_ids(w)
        lst.clearSelection()
        lst.setCurrentItem(lst.item(ids.index(ball)))                     # (a layer of another artboard)
        shots.settle()
        self.assertEqual((s.kid, s.selected_ids, s.artboard_selected), (self.c, {ball}, False))
        ell = named(self.root, self.a, "Ellipse")
        b = next(b for b in document.boxes(self.root["compounds"][self.a]) if b.clip["id"] == ell["id"])
        click(w.preview, w.canvas.to_widget(b.cx, b.cy))                  # (on the canvas: the list follows)
        shots.settle()
        self.assertEqual({it.data(Qt.UserRole) for it in lst.selectedItems()}, {ell["id"]})
        click(w.preview, w.canvas.label_rect(self.c).center())
        shots.settle()
        self.assertEqual({it.data(Qt.UserRole) for it in lst.selectedItems()}, {AB + self.c})

    def test_an_artboard_row_picture_follows_an_edit_once_the_document_rests(self):
        from kiasedesign import window
        s, w = self.s, self.w
        lst = w.layers.list
        i = layer_ids(w).index(AB + self.a)
        row = lst.itemWidget(lst.item(i))
        pic = lambda r: next(lab for lab in r.findChildren(window.QLabel) if lab.pixmap() is not None and
                             not lab.pixmap().isNull()).pixmap().toImage()
        before = pic(row)
        ell = named(self.root, self.a, "Ellipse")
        s.apply("顏色", lambda lvl: edit.set_param(lvl, ell["id"], "asset", "color", "#00ff00"))
        self.assertEqual(pic(lst.itemWidget(lst.item(i))), before)        # (the picture it had, meanwhile)
        shots.settle(3)
        QTest.qWait(window.BOARD_THUMB_MS + 200)
        shots.settle(3)
        self.assertNotEqual(pic(lst.itemWidget(lst.item(i))), before)
        self.assertFalse(w._boards_due)

    def test_rows_dragged_into_another_order_and_into_another_artboard(self):
        s, w = self.s, self.w
        own = [c["id"] for c in edit.layers(self.root["compounds"][self.a])]
        w.restack({"": [AB + self.a, AB + self.c, AB + self.b], AB + self.a: own})       # (畫板 1 dragged to the top)
        self.assertEqual(s.boards(), [self.b, self.c, self.a])
        w.restack({"": [AB + self.a, AB + self.c, AB + self.b], AB + self.a: own[1:] + own[:1]})
        self.assertEqual([c["id"] for c in edit.layers(self.root["compounds"][self.a])], own[1:] + own[:1])
        was = on_page(self.root, self.a, own[3])
        n = len(s.history.undo_stack)
        w.layers_moved_into([own[3]], AB + self.b, [own[3]])              # (a layer's row dropped among 畫板 2's)
        self.assertEqual(document.level_of(self.root, s.page, own[3]), self.b)
        for u, v in zip(was, on_page(self.root, self.b, own[3])):
            self.assertAlmostEqual(u, v, delta=0.05, msg="in place on the page")
        self.assertEqual(len(s.history.undo_stack), n + 1)
        w.layers_moved_out([own[3]], [AB + self.a, AB + self.c, AB + self.b, own[3]])    # (out of every artboard's rows)
        self.assertEqual(document.level_of(self.root, s.page, own[3]), s.page["pasteboard"])
        tid = next(t["id"] for t in self.root["compounds"][self.a]["tracks"] if t["clips"][0]["id"] == own[0])
        w.set_flags([f"{self.a}/{tid}"], "hidden", True)                  # (the eye of a row)
        self.assertTrue(next(t for t in self.root["compounds"][self.a]["tracks"] if t["id"] == tid).get("hidden"))


class ExportAndFileTests(Base):
    def test_export_writes_the_picked_artboard_or_each_of_them_never_the_pasteboard(self):
        s, w = self.s, self.w
        comps = self.root["compounds"]
        comps[self.b].update(design_fill="#c02020")
        comps[self.c].update(design_fill_on=False)
        s.set_level(self.c)
        w.add_shape("shape.rect", QRectF(100, 100, 200, 200))
        s.set_level(self.a)
        s.select({named(self.root, self.a, "Ellipse")["id"]})
        s.move_selection_to(None)                                         # (the ellipse on the pasteboard)
        self.assertTrue(s.on_pasteboard())
        s.select(())
        rows = [{"scale": 1.0, "suffix": "", "format": "PNG"}]
        out = os.path.join(self.dir, "one")
        os.makedirs(out)
        self.assertEqual([os.path.basename(p) for p in w.export_files(out, rows)], ["畫板 1.png"])     # (on the pasteboard: the first)
        s.select_artboard(self.b)
        self.assertEqual([os.path.basename(p) for p in w.export_files(out, rows)], ["畫板 2.png"])
        img = QImage(os.path.join(out, "畫板 2.png"))
        self.assertEqual((img.width(), img.height()), (393, 852))
        self.assertEqual(img.pixelColor(10, 10), QColor("#c02020"))
        w.design.tabs.setCurrentIndex(1)
        shots.settle()
        self.assertIn("export_all", w.design.fields)
        comps[self.b]["name"] = "畫板 1"                                  # (two of a name: neither file is lost)
        every = os.path.join(self.dir, "all")
        os.makedirs(every)
        done = w.export_files(every, rows + [{"scale": 0.5, "suffix": "@half", "format": "WEBP"}, {"scale": 1.0, "suffix": "", "format": "JPG"}], every=True)
        self.assertEqual(sorted(os.path.basename(p) for p in done),
                         sorted(f"{n}{x}" for n in ("畫板 1", "畫板 1-2", "畫板 3") for x in (".png", "@half.webp", ".jpg")))
        first = QImage(os.path.join(every, "畫板 1.png"))
        self.assertEqual((first.width(), first.height()), (1280, 840))
        ell_at = (640, 336)                                               # (where the ellipse was: it is on the pasteboard now)
        self.assertEqual(first.pixelColor(*ell_at), QColor("#f4f1ea"), "what lies on the pasteboard is not exported")
        clear = QImage(os.path.join(every, "畫板 3.png"))
        self.assertTrue(clear.hasAlphaChannel())
        self.assertEqual(clear.pixelColor(900, 900).alpha(), 0, "a see-through artboard is a see-through PNG")
        self.assertEqual(clear.pixelColor(200, 200), QColor("#7a7aff"))
        half = QImage(os.path.join(every, "畫板 3@half.webp"))
        self.assertEqual((half.width(), half.height()), (540, 540))
        self.assertEqual(half.pixelColor(450, 450).alpha(), 0)

    def test_everything_comes_back_from_the_file(self):
        s, w = self.s, self.w
        comps = self.root["compounds"]
        s.select_artboard(self.b)
        w.design.set_value("color", "#c02020")
        w.design.set_value("clip_content", False)
        s.rename_artboard(self.b, "手機")
        s.move_artboard(self.b, 1400, -60)
        s.select_artboard(self.c)
        w.design.set_value("fill", False)
        s.set_level(self.c)
        w.add_shape("shape.rect", QRectF(100, 100, 200, 200))
        s.set_level(self.a)
        ell = named(self.root, self.a, "Ellipse")["id"]
        s.select({ell})
        s.move_selection_to(None)
        where = on_page(self.root, s.page["pasteboard"], ell)
        s.order_artboards([self.b, self.c, self.a])                       # (top first: 畫板 1 is the first of the page)
        w.fit_all()
        s.select(())                                                       # (nothing outlined: the file keeps no selection)
        before = self.shot()
        path = os.path.join(self.dir, "three.kdesign")
        self.assertTrue(w.save_as(path=path))
        ids = {k: [c["id"] for c in edit.layers(comps[k])] for k in s.levels()}
        shown = [(comps[k].get("name"), document.rect_of(self.root, k), comps[k].get("design_fill_on", True),
                  comps[k].get("design_fill", "#ffffff"), comps[k].get("design_clip", True)) for k in s.boards()]
        w.close_document(0, ask=False)
        doc = w.open_file(path)
        shots.settle(10)
        s2 = doc.session
        root, comps2 = s2.root, s2.root["compounds"]
        self.assertEqual(s2.boards(), [self.a, self.c, self.b])
        self.assertEqual(s2.kid, self.a)
        self.assertEqual([(comps2[k].get("name"), document.rect_of(root, k), comps2[k].get("design_fill_on", True),
                           comps2[k].get("design_fill", "#ffffff"), comps2[k].get("design_clip", True)) for k in s2.boards()], shown)
        self.assertEqual({k: [c["id"] for c in edit.layers(comps2[k])] for k in s2.levels()}, ids)
        pb = s2.page["pasteboard"]
        for u, v in zip(where, on_page(root, pb, ell)):
            self.assertAlmostEqual(u, v, delta=0.01)
        w.fit_all()
        after = self.shot()
        a, b = render.image_to_array(before).astype(int), render.image_to_array(after).astype(int)
        self.assertLess((abs(a - b).max(axis=2) > 2).mean(), 0.002, "the page looks the same")
        small = QImage.fromData(kdesign.read_preview(path))
        self.assertAlmostEqual(small.width() / small.height(), 1280 / 840, delta=0.01)       # (preview.png: the first artboard)
        self.assertEqual(small.pixelColor(5, 5), QColor("#f4f1ea"))
        self.assertEqual(layer_ids(w)[:1], [AB + self.b])
        self.assertFalse(doc.dirty())


if __name__ == "__main__":
    unittest.main()
