"""KiaseDesign's components (元件): 建立元件 makes the selected layers a component - KiaseCut's static component - kept on a page
of its own that is not listed, with an instance in their place, where they were and as big; the 元件 list places more
(dragged onto the canvas or 放到畫板上), a double-click opens one to edit it and 完成 / Esc goes back; its 參數 are bound in it
and set on each instance (the right panel), ↺ gives the component's value back; instances keep the layer pictures (no whole
redraw); all of it comes back from the file, and KiaseCut's importer lists artboards only."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import components, edit, gpu, project, render  # noqa: E402
from kiasecut.ui.layerpictures import Layered  # noqa: E402
from kiasedesign import document, kdesign, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if project.clip_name(c) == name)


def ext(level, cid):
    return document.extents([b for b in document.boxes(level) if b.clip["id"] == cid])


class Base(unittest.TestCase):
    def setUp(self):
        self.w = w = DesignWindow(*document.demo())
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    @property
    def s(self):
        return self.w.session

    def make(self, *names):
        lvl = self.s.level()
        ids = {named(lvl, n)["id"] for n in names}
        self.s.select(ids, next(iter(ids)))
        kid = self.w.create_component()
        shots.settle()
        return kid


class MakeTests(Base):
    def test_made_in_place_on_a_page_of_its_own(self):
        s = self.s
        lvl = s.level()
        before = document.extents([b for b in document.boxes(lvl) if project.clip_name(b.clip) in ("Rectangle", "Title")])
        pages = s.pages()
        kid = self.make("Rectangle", "Title")
        self.assertTrue(components.is_component(s.root["compounds"][kid]))
        inst = s.selected_clips()[0]
        self.assertEqual((inst["type"], inst["compound_id"]), ("compound", kid))
        for a, b in zip(ext(s.level(), inst["id"]), before):
            self.assertAlmostEqual(a, b, delta=1.0)                        # (where they were, as big)
        comp = s.root["compounds"][kid]
        self.assertEqual({project.clip_name(c) for c in edit.layers(comp)}, {"Rectangle", "Title"})
        self.assertEqual(s.pages(), pages)                                 # (its page is not listed)
        self.assertNotIn(kid, document.artboard_ids(s.root))
        self.assertEqual(document.components(s.root), [kid])
        self.w.undo()
        self.assertEqual(document.components(s.root), [])
        named(s.level(), "Rectangle")

    def test_placed_from_the_list_dropped_and_deleted_only_when_unused(self):
        s = self.s
        kid = self.make("Ellipse")
        comp = s.root["compounds"][kid]
        self.w.toggle_rail("components")
        shots.settle()
        self.assertEqual(self.w.side.pages["components"].list.count(), 1)
        made = self.w.place_component(kid)
        self.assertEqual(made["compound_id"], kid)
        e = ext(s.level(), made["id"])
        self.assertAlmostEqual(e[2] - e[0], comp["width"], delta=1.0)     # (at its own size)
        ox, oy = s.origin()
        self.w.canvas.componentDropped.emit(kid, ox + 300.0, oy + 200.0)
        shots.settle()
        dropped = s.selected_clips()[0]
        e = ext(s.level(), dropped["id"])
        self.assertAlmostEqual((e[0] + e[2]) / 2, 300.0, delta=1.0)
        self.assertEqual(len(document.instances(s.root, kid)), 3)
        self.w.delete_component(kid)
        self.assertIn(kid, document.components(s.root))                    # (still used)


class EditTests(Base):
    def test_double_click_opens_it_an_edit_shows_on_every_instance_and_done_goes_back(self):
        s = self.s
        board = s.kid
        kid = self.make("Rectangle")
        self.w.place_component(kid)
        before = document.picture(s.root, board)
        inst = document.instances(s.root, kid)[0][1]
        s.select(())
        self.w.canvas.redraw()
        shots.settle()
        b = next(b for b in document.boxes(s.level()) if b.clip["id"] == inst["id"])
        ox, oy = s.origin()
        pv = self.w.preview
        r = self.w.canvas.board_rect(board)
        k = r.width() / s.level()["width"]
        at = QPoint(round(r.x() + b.cx * k), round(r.y() + b.cy * k))
        QTest.mouseDClick(pv, Qt.LeftButton, Qt.NoModifier, at)
        shots.settle()
        self.assertEqual(s.editing(), kid)
        self.assertTrue(self.w.context.done.isVisible())
        rect = named(s.level(), "Rectangle")
        s.apply("顏色", lambda lvl: edit.set_param(lvl, rect["id"], "asset", "color", "#ff00aa"))
        self.assertNotEqual(document.picture(s.root, board).pixelColor(int(b.cx), int(b.cy)),
                            before.pixelColor(int(b.cx), int(b.cy)))
        self.w.context.done.click()
        self.assertIsNone(s.editing())
        self.assertEqual(s.kid, board)
        del ox, oy

    def test_parameters_bound_in_it_set_on_each_instance(self):
        s = self.s
        kid = self.make("Rectangle", "Title")
        inst = s.selected_clips()[0]["id"]
        s.edit_component(kid)
        title = named(s.level(), "Title")
        s.root_edit("p", lambda root: edit.add_param(root, kid, "text", "標題", [[title["id"], "content"]]) and True)
        s.root_edit("p", lambda root: edit.add_param(root, kid, "color", "主色",
                                                       [[named(root["compounds"][kid], "Rectangle")["id"], "color"]]) and True)
        self.assertFalse(self.w.layers_page.panel.params_box.isHidden())     # (its 參數 under the layers)
        s.leave_component()
        s.select({inst}, inst)
        shots.settle()
        fields = self.w.design.fields
        ptext, pcol = components.params(s.root["compounds"][kid])
        fields["inst:" + ptext["id"]].setText("Hello")
        fields["inst:" + ptext["id"]].editingFinished.emit()
        self.w.design.set_value("inst:" + pcol["id"], "#00ff00")
        c = edit.find(s.level(), inst)[1]
        self.assertEqual(components.value(c, ptext, 0), "Hello")
        self.assertEqual([round(x, 2) for x in components.value(c, pcol, 0)[:3]], [0.0, 1.0, 0.0])
        self.assertTrue(fields["inst:" + ptext["id"] + ":reset"].isEnabled())
        self.w.set_instance_param(ptext["id"], None)
        self.assertEqual(components.value(edit.find(s.level(), inst)[1], ptext, 0), "KiaseDesign")

    def two_instances(self):
        """(the design panel, the text parameter, the ids of two instances of one component)"""
        s = self.s
        kid = self.make("Rectangle", "Title")
        one = s.selected_clips()[0]["id"]
        title = named(s.root["compounds"][kid], "Title")
        s.root_edit("p", lambda root: edit.add_param(root, kid, "text", "標題", [[title["id"], "content"]]) and True)
        self.w.layer_action("copy")
        shots.settle()
        two = s.selected_clips()[0]["id"]
        self.assertNotEqual(one, two)
        self.assertEqual(edit.find(s.level(), two)[1]["compound_id"], kid)
        s.select({one}, one)
        shots.settle()
        self.w.activateWindow()
        return self.w.design, components.params(s.root["compounds"][kid])[0], one, two

    def test_a_text_half_typed_stays_off_the_next_instance(self):
        """An instance's text typed without Enter, then another instance of the same component picked: that one keeps - and shows - its own."""
        design, p, one, two = self.two_instances()
        s = self.s
        field = design.fields["inst:" + p["id"]]
        field.setFocus()
        shots.settle()
        self.assertTrue(field.hasFocus())
        field.selectAll()
        QTest.keyClicks(field, "typed")
        s.select({two}, two)
        shots.settle()
        self.assertEqual(design.fields["inst:" + p["id"]].text(), "KiaseDesign")
        design.fields["inst:" + p["id"]].setFocus()
        self.w.preview.setFocus()
        shots.settle()
        self.assertEqual([components.value(edit.find(s.level(), i)[1], p, 0) for i in (one, two)], ["KiaseDesign", "KiaseDesign"])

    def test_a_text_typed_stays_while_the_same_instance_is_picked(self):
        design, p, one, _two = self.two_instances()
        field = design.fields["inst:" + p["id"]]
        field.setFocus()
        shots.settle()
        field.selectAll()
        QTest.keyClicks(field, "typed")
        design.refresh()
        self.assertTrue(field.hasFocus())
        self.assertEqual(field.text(), "typed")
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual(components.value(edit.find(self.s.level(), one)[1], p, 0), "typed")

    def test_a_number_field_shows_the_layer_picked(self):
        """The field that was typed in is the next layer's too: not the last one's number under it."""
        design, _p, one, two = self.two_instances()
        s = self.s
        design.set_value("rotation", 40.0)
        shots.settle()
        design.fields["rotation"].setFocus()
        shots.settle()
        s.select({two}, two)
        shots.settle()
        self.assertEqual(design.fields["rotation"].value(), 0.0)
        self.assertEqual([edit.find(s.level(), i)[1]["transform"].get("rotation", 0.0) for i in (one, two)], [40.0, 0.0])


    def test_a_number_half_typed_is_not_shown_for_the_layer_picked(self):
        """Clicked into and typed, no Enter: the number is the first layer's; the box shows the next one's and follows it."""
        design, _p, one, two = self.two_instances()
        s = self.s
        rotation = lambda i: edit.find(s.level(), i)[1]["transform"].get("rotation", 0.0)
        s.apply("旋轉", lambda lvl: edit.set_param(lvl, two, "transform", "rotation", 7.0))
        shots.settle()
        box = design.fields["rotation"]
        QTest.mouseClick(box.lineEdit(), Qt.LeftButton)
        shots.settle()
        self.assertTrue(box.editing)
        box.lineEdit().selectAll()
        QTest.keyClicks(box.lineEdit(), "55")
        s.select({two}, two)
        shots.settle()
        box = design.fields["rotation"]
        self.assertEqual((rotation(one), rotation(two)), (55.0, 7.0))
        self.assertEqual(box.value(), 7.0)
        self.assertFalse(box.busy())
        s.apply("旋轉", lambda lvl: edit.set_param(lvl, two, "transform", "rotation", 20.0))
        shots.settle()
        self.assertEqual(box.value(), 20.0)


class DrawAndFileTests(Base):
    def test_instances_keep_the_layer_pictures(self):
        s = self.s
        self.make("Rectangle", "Ellipse")
        v = s.view()
        was = gpu.enabled
        gpu.enabled = False
        self.addCleanup(setattr, gpu, "enabled", was)
        img = Layered(render.Renderer()).render(v, 0, 640, 420)
        self.assertIsNotNone(img)                                           # (not left to a whole redraw)
        whole = render.Renderer().render(v, 0, 640, 420, alpha=True)
        a, b = render.image_to_array(img).astype(int), render.image_to_array(whole).astype(int)
        self.assertLessEqual(abs(a - b).max(), 3)

    def test_it_comes_back_from_the_file_and_kiasecut_lists_artboards_only(self):
        from kiasecut.importers import kdesign as importer
        d = tempfile.mkdtemp(prefix="kdesign-comp-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        kid = self.make("Rectangle")
        path = os.path.join(d, "c.kdesign")
        kdesign.write(path, self.s.root)
        root, _kept = kdesign.read(path)
        self.assertEqual(document.components(root), [kid])
        self.assertTrue(components.is_component(root["compounds"][kid]))
        doc = importer.Doc(path, root, b"", 0, 0)
        self.assertNotIn(kid, [a["id"] for a in importer.artboards(doc)])


if __name__ == "__main__":
    unittest.main()
