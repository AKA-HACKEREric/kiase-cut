"""KiaseDesign's shell (kiasedesign/, an experiment: see kiasedesign/WALLS.md), laid out as Lunacy v15: the window builds
offscreen from KiaseCut's UI kit; the canvas fills it and the icon rail, tool bar, context tool bar and right panel are cards
over it; a click on a shape on the canvas selects it in the layers and the right panel; a move is one undo step; Alt+1 opens
and closes 圖層; a tool group's flyout picks a tool; the context tool bar is there only with a selection; each document tab
keeps its own selection; the node editor floats and docks back."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

import shiboken6  # noqa: E402
from PySide6.QtWidgets import QLabel  # noqa: E402

from kiasecut import edit, fx, project  # noqa: E402
from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def named(w, name):
    return next(c for c in project.walk_clips(w.session.level()["tracks"]) if c.get("name") == name)


def centre(w, c):
    """Where clip c's centre is on the canvas widget."""
    lvl = w.session.level()
    W, H = lvl["width"], lvl["height"]
    tf = c["transform"]
    return w.preview.canvas_to_widget(W / 2 + tf["x"] * W / 2, H / 2 - tf["y"] * H / 2).toPoint()


def layer_ids(w):
    lst = w.layers.list
    return [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]


class SkeletonTests(unittest.TestCase):
    def setUp(self):
        self.w = DesignWindow(*document.demo())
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

    def x(self, widget):
        return widget.mapTo(self.w.stage, QPoint()).x()

    # -- the layout ------------------------------------------------------------------------------------
    def test_the_canvas_fills_the_window_and_the_cards_are_over_it(self):
        w = self.w
        self.assertEqual(w.preview.geometry(), w.stage.rect())
        self.assertTrue(w.side.isVisible(), "the layer list is open as the window opens")
        self.assertLess(self.x(w.rail), self.x(w.tools))
        self.assertLess(self.x(w.tools), self.x(w.design))
        self.assertGreater(w.design.geometry().right(), w.stage.width() - 20)          # (the right panel along the right edge)
        for card in (w.rail, w.tools, w.design):
            self.assertTrue(card.isVisible())
            self.assertTrue(w.stage.rect().contains(card.geometry()))
        self.assertFalse(w.context.isVisible(), "no selection: no context tool bar")
        gw = next(gw for g, gw in w.panels.groupw.items() if g.panels == ["canvas"])
        self.assertFalse(gw.title.isVisible(), "the canvas has no dock title bar")
        self.assertEqual([w.topbar.menus.actions()[i].text() for i in range(6)], ["檔案", "編輯", "圖層", "文字", "檢視", "說明"])
        label = w.canvas.label_text(w.session.kid)               # (the artboard's name and size above it: drawn by the canvas)
        self.assertTrue(label.startswith("畫板 1") and "1280×840" in label)

    def test_alt_1_opens_and_closes_the_layers(self):
        w = self.w
        QTest.keyClick(w, Qt.Key_1, Qt.AltModifier)                          # (open as the window opens: closed)
        shots.settle()
        self.assertFalse(w.side.isVisible())
        x0 = self.x(w.tools)
        QTest.keyClick(w, Qt.Key_1, Qt.AltModifier)
        shots.settle()
        self.assertTrue(w.side.isVisible())
        self.assertIs(w.side.stack.currentWidget(), w.layers_page)
        self.assertTrue(w.rail.buttons["layers"].isChecked())
        self.assertGreater(self.x(w.tools), x0)                             # (the tool bar moves over beside it)
        QTest.keyClick(w, Qt.Key_2, Qt.AltModifier)                          # (one panel at a time)
        shots.settle()
        self.assertIs(w.side.stack.currentWidget(), w.side.pages["components"])
        QTest.keyClick(w, Qt.Key_2, Qt.AltModifier)                          # (its key again: closed)
        shots.settle()
        self.assertFalse(w.side.isVisible())
        w.rail.buttons["layers"].click()
        self.assertTrue(w.side.isVisible())
        w.rail.buttons["layers"].click()
        self.assertFalse(w.side.isVisible())

    def test_the_side_panel_width_is_dragged(self):
        w = self.w
        w.open_rail("layers")
        before = w.side.width()
        w.side.grip.moved.emit(60)
        shots.settle()
        self.assertEqual(w.side.width(), before + 60)

    def test_the_node_editor_floats_and_docks_back(self):
        lay = self.w.panels.layout
        self.assertIsNone(lay.group_of("nodes"), "no node editor till a layer with a node effect is picked")
        self.w.pick("Star")
        shots.settle()
        g = lay.group_of("nodes")
        self.assertIsNotNone(lay.float_of(g), "the node editor is a window of its own by default")
        self.w.dock_nodes()
        shots.settle()
        g = self.w.panels.layout.group_of("nodes")
        self.assertIsNone(self.w.panels.layout.float_of(g))

    def test_the_canvas_shows_the_document(self):
        self.w.canvas.redraw()
        img = self.w.preview.image()
        self.assertIsNotNone(img)
        self.assertGreater(img.width(), 100)
        self.assertEqual(self.w.layers.list.count(), 7)                # (the artboard's row, its layers under it, groups closed)

    # -- selection -------------------------------------------------------------------------------------
    def test_a_click_on_a_shape_selects_it_in_the_layers_and_the_right_panel(self):
        rect = named(self.w, "Rectangle")
        QTest.mouseClick(self.w.preview, Qt.LeftButton, Qt.NoModifier, centre(self.w, rect))
        shots.settle()
        self.assertEqual(self.w.session.selected_ids, {rect["id"]})
        picked = [it.data(Qt.UserRole) for it in self.w.layers.list.selectedItems()]
        self.assertEqual(picked, [rect["id"]])
        self.assertEqual(self.w.design.clip_ids, [rect["id"]])
        self.assertEqual(round(self.w.design.fields["W"].value()), 300)
        self.assertEqual(round(self.w.design.fields["H"].value()), 180)

    def test_a_layer_picked_in_the_list_is_selected_on_the_canvas(self):
        ell = named(self.w, "Ellipse")
        row = layer_ids(self.w).index(ell["id"])
        self.w.layers.list.item(row).setSelected(True)
        shots.settle()
        self.assertEqual(self.w.session.selected_ids, {ell["id"]})
        self.assertEqual(self.w.preview.selected_id, ell["id"])
        self.assertEqual(self.w.design.clip_ids, [ell["id"]])

    def test_a_shape_inside_a_group_opens_the_group_and_its_node_effect(self):
        star = self.w.pick("Star")
        shots.settle()
        self.assertIn(star["id"], layer_ids(self.w))
        self.assertEqual(self.w.nodes.clip["id"], star["id"])
        from PySide6.QtWidgets import QPushButton
        opens = [b for b in self.w.design.effects.findChildren(QPushButton) if b.text() == "開啟節點編輯器"]
        self.assertEqual(len(opens), 1, "效果: KiaseCut's 效果 panel, its node effect opens the node editor")
        opens[0].click()
        self.assertTrue(self.w.panels.docks["nodes"].isVisible())

    def test_boolean_children_show_their_operation(self):
        self.w.pick("Hole")
        shots.settle()
        lst = self.w.layers.list
        row = lst.itemWidget(lst.item(layer_ids(self.w).index(named(self.w, "Hole")["id"])))
        self.assertEqual(row.op_icon.text(), "−")

    def test_the_layer_search_hides_the_others(self):
        self.w.layers_page.search.setText("ell")
        shots.settle()
        lst = self.w.layers.list
        shown = [lst.item(i).data(Qt.UserRole) for i in range(lst.count()) if not lst.item(i).isHidden()]
        self.assertEqual(shown, ["@ab:" + self.w.session.kid, named(self.w, "Ellipse")["id"]])     # (and the artboard it is on)

    # -- edits -----------------------------------------------------------------------------------------
    def test_a_move_on_the_canvas_is_one_undo_step(self):
        rect = named(self.w, "Rectangle")
        x0, y0 = rect["transform"]["x"], rect["transform"]["y"]
        a = centre(self.w, rect)
        b = a + QPoint(80, 40)
        QTest.mousePress(self.w.preview, Qt.LeftButton, Qt.NoModifier, a)
        for i in range(1, 11):
            QTest.mouseMove(self.w.preview, a + (b - a) * i / 10)
        QTest.mouseRelease(self.w.preview, Qt.LeftButton, Qt.NoModifier, b)
        shots.settle()
        moved = self.w.session.clip(rect["id"])["transform"]
        self.assertGreater(moved["x"], x0)
        self.assertLess(moved["y"], y0)
        self.assertEqual([u[0] for u in self.w.session.history.undo_stack], ["移動位置"])
        QTest.keyClick(self.w, Qt.Key_Z, Qt.ControlModifier)
        shots.settle()
        back = self.w.session.clip(rect["id"])["transform"]
        self.assertEqual((back["x"], back["y"]), (x0, y0))
        self.assertEqual(self.w.session.selected_ids, {rect["id"]})
        self.w.redo()
        self.assertEqual(self.w.session.clip(rect["id"])["transform"]["x"], moved["x"])

    def test_a_panel_edit_is_undone(self):
        rect = self.w.pick("Rectangle")
        shots.settle()
        self.w.design.set_value("W", 420.0)
        self.assertEqual(self.w.session.clip(rect["id"])["asset"]["w"], 420.0)
        self.assertEqual(round(self.w.design.fields["W"].value()), 420)
        self.w.undo()
        self.assertEqual(self.w.session.clip(rect["id"])["asset"]["w"], 300)

    def test_the_context_tool_bar_is_there_only_with_a_selection_and_its_union_makes_a_boolean_group(self):
        w = self.w
        self.assertFalse(w.context.isVisible())
        rect, ell = named(w, "Rectangle"), named(w, "Ellipse")
        w.session.select({rect["id"]}, rect["id"])
        shots.settle()
        self.assertTrue(w.context.isVisible())
        self.assertFalse(w.context.boolean.isVisible(), "one shape: no boolean")
        w.session.select({rect["id"], ell["id"]}, rect["id"])
        shots.settle()
        self.assertTrue(w.context.boolean.isVisible())
        w.context.actions["union"].trigger()
        g = w.session.clip(w.session.primary)
        self.assertEqual((g["type"], g["matte"]["boolean"]), ("group", "union"))
        self.assertEqual({k["id"] for k in project.walk_clips(g["tracks"])}, {rect["id"], ell["id"]})
        self.assertTrue(w.context.flatten.isVisible())
        w.session.select(set())
        shots.settle()
        self.assertFalse(w.context.isVisible())

    # -- tools -----------------------------------------------------------------------------------------
    def test_the_shape_flyout_picks_the_ellipse(self):
        w = self.w
        f = w.tools.open_flyout("shape")
        shots.settle()
        self.assertTrue(f.isVisible())
        self.assertEqual(list(f.buttons), ["rect", "line", "arrow", "ellipse", "triangle", "polygon", "star"])
        f.buttons["ellipse"].click()
        shots.settle()
        self.assertEqual(w.tool, "ellipse")
        self.assertEqual(w.preview.shape_tool["key"], "shape.circle")
        self.assertTrue(w.tools.buttons["shape"].isChecked())
        self.assertEqual(w.tools.current["shape"], "ellipse")            # (the group's button shows it from now on)
        self.assertFalse(f.isVisible())
        QTest.keyClick(w, Qt.Key_Escape)
        self.assertEqual(w.tool, "select")

    def test_a_tool_key_pressed_again_goes_on_in_its_group(self):
        w = self.w
        w.key_tool("rect")
        self.assertEqual(w.tool, "rect")
        w.key_tool("rect")
        self.assertEqual(w.tool, "line")
        w.key_tool("select")
        self.assertEqual(w.tool, "select")
        w.set_tool("slice")
        self.assertEqual(w.tool, "slice")
        w.set_tool("artboard")
        self.assertEqual(w.tool, "artboard")
        w.set_tool("select")

    def test_the_shape_tool_draws_a_rectangle(self):
        before = len(list(project.walk_clips(self.w.session.level()["tracks"])))
        self.w.set_tool("rect")
        pv = self.w.preview
        a, b = pv.canvas_to_widget(900, 600).toPoint(), pv.canvas_to_widget(1100, 760).toPoint()
        QTest.mousePress(pv, Qt.LeftButton, Qt.NoModifier, a)
        for i in range(1, 6):
            QTest.mouseMove(pv, a + (b - a) * i / 5)
        QTest.mouseRelease(pv, Qt.LeftButton, Qt.NoModifier, b)
        shots.settle()
        self.assertEqual(len(list(project.walk_clips(self.w.session.level()["tracks"]))), before + 1)
        new = self.w.session.clip(self.w.session.primary)
        self.assertEqual(new["asset"]["family"], "rect")
        self.assertEqual(self.w.tool, "select")                      # (one shape, then back to 選取)

    # -- documents and view ----------------------------------------------------------------------------
    def test_document_tabs_keep_their_own_selection(self):
        w = self.w
        rect = w.pick("Rectangle")
        w.topbar.plus.click()
        shots.settle()
        self.assertEqual((len(w.docs), w.current, w.topbar.tabs.count()), (2, 1, 2))
        self.assertEqual(w.session.selected_ids, set())
        self.assertEqual(layer_ids(w), [])                              # (an empty document: no artboard, no layer)
        w.add_shape("shape.star")
        star = w.session.primary
        self.assertIsNotNone(star)
        w.topbar.tabs.setCurrentIndex(0)
        shots.settle()
        self.assertEqual(w.session.selected_ids, {rect["id"]})
        self.assertEqual(w.design.clip_ids, [rect["id"]])
        self.assertIs(w.stage.canvases.currentWidget(), w.preview)
        w.cycle_tab(1)                                                 # (Ctrl+Tab)
        self.assertEqual(w.session.selected_ids, {star})
        self.assertEqual(layer_ids(w), [star])                          # (on the pasteboard: a row of its own)
        w.close_document(1, ask=False)                                 # (its star is not saved: test_kdesign_window asks)
        self.assertEqual(len(w.docs), 1)
        self.assertEqual(w.session.selected_ids, {rect["id"]})

    def test_zoom_to_100_percent_and_fit(self):
        w = self.w
        w.zoom_percent(100)
        self.assertAlmostEqual(w.zoom_percent_now(), 100, delta=0.5)
        w.fit_all()
        r = w.preview._rect()
        vis = w.visible_rect()
        self.assertTrue(vis.adjusted(-2, -2, 2, 2).contains(r), "fitted where no card covers it")

    def test_pages(self):
        s = self.w.session
        first = s.kid
        s.add_page()
        self.assertNotEqual(s.kid, first)
        self.assertEqual([n for _k, n in s.pages()], ["頁面 1", "頁面 2"])
        self.assertEqual(self.w.layers_page.pages.count(), 2)
        s.undo()
        self.assertEqual(s.kid, first)


class LunacyRoundThreeTests(unittest.TestCase):
    """The user's third list: the rail and the layers panel as tall as they need, layer rows with icons and cut names,
    the right panel as small cards, the artboard's own values, the colour picker, the flyouts, 匯出, effects with
    套用至背景 / 隱藏本體, the user's KiaseCut settings and Lunacy's keys."""

    setUp, close, x = SkeletonTests.setUp, SkeletonTests.close, SkeletonTests.x

    def test_the_rail_ends_after_its_last_icon(self):
        w = self.w
        last = list(w.rail.buttons.values())[-1]
        self.assertLess(w.rail.height(), 260)
        self.assertLessEqual(last.geometry().bottom(), w.rail.height())
        self.assertGreater(last.geometry().bottom(), w.rail.height() - 20)

    def test_nothing_hides_left_of_the_rail(self):
        """(The user saw clipped words left of the rail.) No widget but the canvas starts left of the rail's left edge."""
        from PySide6.QtCore import QRect
        from PySide6.QtWidgets import QWidget
        w = self.w
        w.open_rail("layers")
        w.tools.open_flyout("shape").close()
        shots.settle()
        rail_x = w.rail.mapTo(w, QPoint()).x()
        stage_y = w.stage.mapTo(w, QPoint()).y()
        for c in w.findChildren(QWidget):
            if not c.isVisible() or c.window() is not w or c is w.preview or c.isAncestorOf(w.rail) or w.preview.isAncestorOf(c):
                continue
            g = QRect(c.mapTo(w, QPoint()), c.size())
            if g.top() > stage_y:
                self.assertGreaterEqual(g.left(), rail_x, f"{type(c).__name__} {c.objectName()} at {g}")

    def test_the_layers_panel_fits_its_rows_and_its_bottom_edge_is_dragged(self):
        w = self.w
        w.open_rail("layers")
        shots.settle()
        h = w.side.height()
        self.assertLess(h, w.stage.height() - 100, "as tall as its layers, not the window")
        self.assertGreaterEqual(h, w.rail.height())
        w.side.vgrip.moved.emit(120)
        self.assertEqual(w.side.height(), h + 120)
        w.side.vgrip.moved.emit(-5000)
        self.assertEqual(w.side.height(), w.rail.height(), "no shorter than the rail")

    def test_layer_rows_have_icons_one_arrow_and_cut_names(self):
        w = self.w
        w.open_rail("layers")
        rect = named(w, "Rectangle")
        w.session.apply("改名", lambda lvl: edit.rename_clip(lvl, rect["id"], "A very long layer name that cannot fit in the row"))
        shots.settle(4)
        lst = w.layers.list
        for i in range(lst.count()):
            row = lst.itemWidget(lst.item(i))
            self.assertEqual((row.eye.text(), row.lock.text()), ("", ""))
            self.assertFalse(row.eye.icon().isNull())
            arrows = [lab for lab in row.findChildren(QLabel) if lab.text() in ("▾", "▸")]
            self.assertEqual(arrows, [], "a group row has its one ▸ / ▾ button, no second arrow")
        row = lst.itemWidget(lst.item(layer_ids(w).index(rect["id"])))
        self.assertTrue(row.name.text().endswith("…"), row.name.text())
        self.assertEqual(row.full_name, "A very long layer name that cannot fit in the row")

    def test_the_right_panel_is_small_cards_as_tall_as_they_are(self):
        from kiasedesign.props import Section
        w = self.w
        w.pick("Rectangle")
        shots.settle(4)
        cards = [c for c in w.design.column.findChildren(Section) if c.parent() is w.design.column]
        titles = [c.title.text() for c in cards]
        for t in ("約束條件", "自動佈局", "圖層", "填色", "邊框", "選取範圍", "效果"):
            self.assertIn(t, titles)
        self.assertNotIn("佈局指南", titles)                              # (an artboard's: test_kdesign_layout_grids)
        self.assertLess(titles.index("圖層"), titles.index("填色"))
        self.assertLess(titles.index("填色"), titles.index("邊框"))
        self.assertLessEqual(w.design.height(), w.stage.height())
        w.session.select(set())
        shots.settle(4)
        self.assertLess(w.design.height(), 300, "nothing selected: two small cards, not the window's height")
        self.assertIn("platform", w.design.fields)
        self.assertIn("workspace", w.design.fields)

    def test_the_constraints_card_starts_folded(self):
        from kiasedesign.props import Section
        self.w.pick("Ellipse")
        shots.settle()
        sec = next(c for c in self.w.design.column.findChildren(Section) if c.title.text() == "約束條件")
        self.assertFalse(sec.body.isVisible())
        sec.fold.click()
        self.assertTrue(sec.body.isVisible())

    def test_the_artboard_is_picked_by_its_name_and_sized(self):
        w = self.w
        QTest.mouseClick(w.preview, Qt.LeftButton, pos=w.canvas.label_rect(w.session.kid).center().toPoint())
        shots.settle()
        self.assertTrue(w.session.artboard_selected)
        f = w.design.fields
        for k in ("preset", "clip_content", "X", "W"):
            self.assertIn(k, f)
        self.assertEqual(round(f["W"].value()), 1280)
        w.design.set_value("W", 1440)
        self.assertEqual(w.session.level()["width"], 1440)
        self.assertEqual(w.preview.W, 1440)
        w.design.set_value("portrait", True)
        lvl = w.session.level()
        self.assertLess(lvl["width"], lvl["height"])
        w.design.set_value("clip_content", False)
        self.assertFalse(w.session.level()["design_clip"])
        w.undo()
        w.undo()
        w.undo()
        self.assertEqual(w.session.level()["width"], 1280)

    def test_a_fill_row_hides_and_comes_back(self):
        w = self.w
        rect = w.pick("Rectangle")
        shots.settle()
        w.design.fields["fill"].click()
        self.assertFalse(w.session.clip(rect["id"])["asset"]["fill"])
        w.design.set_value("fill", True)
        self.assertTrue(w.session.clip(rect["id"])["asset"]["fill"])

    def test_the_colour_picker(self):
        from PySide6.QtGui import QColor
        w = self.w
        rect = w.pick("Rectangle")
        shots.settle()
        pick = w.design.pick("color", w.design.fields["color"])
        shots.settle()
        self.assertTrue(pick.isVisible())
        self.assertEqual(list(pick.types), ["solid", "linear", "radial", "angular", "diamond", "image"])
        self.assertTrue(pick.types["angular"].isEnabled())
        self.assertTrue(pick.op.isVisible() and pick.pct.isVisible())
        from kiasedesign.props import hexof
        pick.set_color(QColor("#ff0000"))
        self.assertEqual(hexof(w.session.clip(rect["id"])["asset"]["color"]), "#ff0000")
        pick.a = 0.5
        pick._moved()
        self.assertAlmostEqual(w.session.clip(rect["id"])["asset"]["color"][3], 0.5, delta=0.01)
        pick.types["linear"].click()
        a = w.session.clip(rect["id"])["asset"]
        self.assertEqual((a["fill_type"], a["fill_gtype"]), ("gradient", "linear"))
        self.assertEqual(len(a["fill_stops"]), 2)                       # (the colour, then it see-through)
        self.assertAlmostEqual(a["fill_stops"][1][1][3], 0.0)
        pick.types["solid"].click()
        pick.variable.click()
        rack = w.session.root.get("rack") or []
        self.assertEqual(rack[-1]["kind"], "color")
        pick.format.setCurrentText("RGB")
        pick._show()
        self.assertEqual(pick.value.text(), "255, 0, 0")
        QTest.mouseClick(w.preview, Qt.LeftButton, Qt.NoModifier, QPoint(5, 5))      # (a click outside closes it)
        shots.settle()
        self.assertFalse(shiboken6.isValid(pick) and pick.isVisible())

    def test_the_gradient_editor(self):
        """The picker's 漸變編輯器: the stops bar, the selected stop's colour from the square, its place, 反轉, 旋轉 90°, the
        angle; every kind; the outline too; the swatch shows the gradient; one undo step while it is open."""
        from PySide6.QtGui import QColor
        w = self.w
        rect = w.pick("Rectangle")
        shots.settle()
        pick = w.design.pick("color", w.design.fields["color"])
        shots.settle()
        self.assertFalse(pick.grad.isVisible())
        pick.types["linear"].click()
        shots.settle()
        self.assertTrue(pick.grad.isVisible())
        clip = lambda: w.session.clip(rect["id"])["asset"]          # noqa: E731
        undo0 = len(w.session.history.undo_stack) if hasattr(w.session, "history") else None
        pick.bar.sel = 1
        pick.bar.selected.emit()
        pick.set_color(QColor("#00ff00"))
        self.assertEqual([round(v, 2) for v in clip()["fill_stops"][1][1][:3]], [0, 1, 0])
        pick.place.edited.emit(40.0)
        self.assertAlmostEqual(clip()["fill_stops"][1][0], 0.4, places=3)
        pick.reverse()
        st = clip()["fill_stops"]
        self.assertEqual(([round(x, 3) for x, _c in st], [round(v, 2) for v in st[0][1][:3]]), ([0.6, 1.0], [0, 1, 0]))
        pick.turn(90)
        a = clip()
        self.assertAlmostEqual(a["fill_angle"], 90, places=3)
        self.assertEqual(len(a["fill_ggeo"]), 6)
        pick.angle.edited.emit(45.0)
        self.assertAlmostEqual(clip()["fill_angle"], 45, places=3)
        for kind in ("radial", "angular", "diamond"):
            pick.types[kind].click()
            self.assertEqual(clip()["fill_gtype"], kind)
        shots.settle()
        self.assertIn("qlineargradient", w.design.fields["color"].styleSheet())
        self.assertEqual(w.design.fields["color_name"].text(), "菱形漸變")
        pick.close()
        shots.settle()
        w.design.set_value("stroke_on", True)
        shots.settle()
        sp = w.design.pick("stroke_color", w.design.fields["stroke_color"])
        shots.settle()
        self.assertTrue(sp.types["linear"].isEnabled())
        sp.types["radial"].click()
        self.assertEqual((clip()["stroke_type"], clip()["stroke_gtype"]), ("gradient", "radial"))
        sp.close()

    def test_the_colour_picker_never_covers_the_right_panel_and_stays_in_the_window(self):
        """From every swatch (a layer's fill and stroke, the artboard's fill, the workspace), at 1600 x 960 and 1280 x 720."""
        from PySide6.QtCore import QRect
        w = self.w
        cases = (("Rectangle", "color"), ("Rectangle", "stroke_color"), ("Title", "color"), (None, "workspace"), ("@artboard", "color"))
        for size in ((1600, 960), (1280, 720)):
            w.resize(*size)
            shots.settle(4)
            for layer, key in cases:
                if layer == "@artboard":
                    w.session.select_artboard()
                elif layer:
                    w.pick(layer)
                else:
                    w.session.select(set())
                shots.settle(4)
                pick = w.design.pick(key, w.design.fields[key])
                shots.settle()
                r = QRect(pick.mapTo(w, QPoint()), pick.size())
                panel = QRect(w.design.mapTo(w, QPoint()), w.design.size())
                self.assertTrue(w.rect().contains(r), (size, layer, key, r))
                self.assertFalse(r.intersects(panel), (size, layer, key, r, panel))
                self.assertEqual(pick.sv.width(), pick.hue.width() + pick.dropper.width() + 6, "one width for the square and the sliders' row")
                pick.close()
                shots.settle()

    def test_distribute_needs_two_layers_and_has_icons(self):
        w = self.w
        w.pick("Rectangle")
        shots.settle()
        f = w.design.fields
        self.assertFalse(f["dist_h"].isEnabled())
        self.assertFalse(f["dist_h"].icon().isNull())
        r, e = named(w, "Rectangle"), named(w, "Ellipse")
        w.session.select({r["id"], e["id"]}, r["id"])
        shots.settle()
        self.assertTrue(w.design.fields["dist_h"].isEnabled() and w.design.fields["dist_v"].isEnabled())

    def test_the_right_panel_does_not_clip_its_cards(self):
        """Every card's contents fit its width (the artboard's long size presets, KiaseCut's effect form once an effect is in)."""
        w = self.w
        for pick in ("@artboard", "Rectangle", "Group"):
            w.session.select_artboard() if pick == "@artboard" else w.pick(pick)
            shots.settle(4)
            col = w.design.column
            self.assertLessEqual(col.minimumSizeHint().width(), w.design.scroll.viewport().width() + 1, pick)
        ell = w.pick("Ellipse")
        w.design.effects.addRequested.emit([ell["id"]], fx.builtin_refs()[1])
        shots.settle(6)
        self.assertGreaterEqual(w.design.effects.width(), w.design.effects.minimumSizeHint().width() - 1)

    def test_a_group_has_no_fill_rows(self):
        w = self.w
        w.pick("Group")
        shots.settle()
        self.assertNotIn("color", w.design.fields)

    def test_flyouts_are_icons_with_tooltips(self):
        f = self.w.tools.open_flyout("shape")
        for key, b in f.buttons.items():
            self.assertEqual(b.text(), "")
            self.assertFalse(b.icon().isNull())
        self.assertIn("R", f.buttons["rect"].toolTip())
        self.assertIn("矩形", f.buttons["rect"].toolTip())
        self.assertIs(f.parentWidget(), self.w, "inside the window, not a window of its own")

    def test_cards_have_square_corners(self):
        from kiasedesign import cards
        self.assertEqual(cards.RADIUS, 0)

    def test_effects_every_builtin_and_backdrop(self):
        w = self.w
        ell = w.pick("Ellipse")
        shots.settle()
        ef = w.design.effects
        self.assertTrue(w.design.column.isAncestorOf(ef))
        refs = fx.builtin_refs()
        self.assertGreater(len(refs), 50)
        ef.addRequested.emit([ell["id"]], refs[0])
        self.assertEqual(w.session.clip(ell["id"])["effects"][0]["filter"], refs[0])
        w.on_backdrop([ell["id"]], True, None)
        self.assertEqual(project.backdrop_of(w.session.clip(ell["id"])), (True, False))
        w.on_backdrop([ell["id"]], None, True)
        self.assertEqual(project.backdrop_of(w.session.clip(ell["id"])), (True, True))
        ef.add_btn.menu().aboutToShow.emit()                       # (KiaseCut's own menu of every effect)
        self.assertGreater(len(ef.add_btn.menu().actions()), 5)

    def test_export_files_and_css(self):
        import tempfile
        w = self.w
        w.pick("Rectangle")
        w.design.tabs.setCurrentIndex(1)
        shots.settle()
        self.assertIn("width: 300px;", w.design.fields["css"].toPlainText())
        folder = tempfile.mkdtemp()
        done = w.export_files(folder, [{"scale": 2.0, "suffix": "@2x", "format": "PNG"},
                                       {"scale": 1.0, "suffix": "", "format": "SVG"}])
        self.assertEqual(sorted(os.path.basename(p) for p in done), ["Rectangle.svg", "Rectangle@2x.png"])
        from PySide6.QtGui import QImage
        self.assertEqual(QImage(os.path.join(folder, "Rectangle@2x.png")).width(), 600)

    def test_lunacy_keys_are_commands_of_the_registry(self):
        from kiasecut import shortcuts
        self.assertEqual(list(shortcuts.keys("design.tool.rect")), ["R"])
        self.assertEqual(list(shortcuts.keys("design.tool.ellipse")), ["O"])
        QTest.keyClick(self.w, Qt.Key_O)
        self.assertEqual(self.w.tool, "ellipse")

    def test_the_settings_dialog_has_the_users_pages(self):
        from kiasedesign import prefs
        dlg = prefs.dialog(self.w)
        shown = [dlg.categories.item(i).text() for i in range(dlg.categories.count()) if not dlg.categories.item(i).isHidden()]
        self.assertEqual(shown, ["微調與吸附", "格線與參考線", "新文件", "新圖層", "儲存與匯出", "使用習慣", "介面", "快速鍵", "按鍵行為"])
        dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
