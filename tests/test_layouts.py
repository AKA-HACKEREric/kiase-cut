"""Panel layouts: the panels as docks (built-in arrangements, side panels leaving their tabs
when the selection has no use for them, the side panel in use) and layout files in
KiaseCut/preset/layout."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow  # noqa: E402

from kiasecut import layouts  # noqa: E402
from kiasecut.ui import dockmodel  # noqa: E402
from kiasecut.ui.docks import ORDER, SIDE, Panels  # noqa: E402

APP = QApplication.instance() or QApplication([])


class FileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.where = layouts.folder(self.dir)

    def test_folder(self):
        self.assertEqual(self.where, os.path.join(self.dir, "KiaseCut", "preset", "layout"))

    def test_names(self):
        self.assertEqual(layouts.clean_name("  a/b:c  "), "a_b_c")
        for bad in ("", "  ", "製圖", "一般剪片", "..."):
            with self.assertRaises(ValueError):
                layouts.clean_name(bad)

    def test_write_read_rename_remove(self):
        self.assertEqual(layouts.list_user(self.where), [])          # (no folder yet)
        layouts.write(self.where, "B", b"\x00\x01state", ["curves"])
        layouts.write(self.where, "a", b"x", [])
        self.assertEqual(layouts.list_user(self.where), ["a", "B"])
        self.assertEqual(layouts.read(self.where, "B"), (b"\x00\x01state", ["curves"]))
        layouts.rename(self.where, "B", "c")
        self.assertEqual(layouts.list_user(self.where), ["a", "c"])
        with self.assertRaises(ValueError):
            layouts.rename(self.where, "a", "c")
        layouts.remove(self.where, "a")
        self.assertEqual(layouts.list_user(self.where), ["c"])

    def test_not_a_layout(self):
        os.makedirs(self.where)
        with open(os.path.join(self.where, "x.json"), "w") as fh:
            fh.write('{"something": 1}')
        with self.assertRaises(ValueError):
            layouts.read(self.where, "x")

    def test_keys(self):
        self.assertEqual(layouts.title(layouts.builtin_key("design")), "製圖")
        self.assertEqual(layouts.title(layouts.user_key("我的")), "我的")


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.win = QMainWindow()
        self.win.resize(1400, 900)
        self.pn = Panels(self.win, {k: QLabel(k) for k in ORDER})
        self.pn.arrange("edit")
        self.win.show()
        QApplication.processEvents()

    def tearDown(self):
        for w in list(self.pn.windows.values()):
            w.close()
        self.win.close()

    def group(self, key):
        return self.pn.layout.group_of(key)

    def gw(self, key):
        return self.pn.groupw[self.group(key)]

    def test_edit_layout_tabs(self):
        self.assertEqual(self.group("library").panels, ["library", "assets", "vfx", "compounds", "transitions", "soundlib"])
        self.assertEqual(self.group("timeline").panels, ["timeline", "nodes", "keysheet", "subtitle_list"])   # (the layers of a picture take the timeline's place; no tab)
        self.assertEqual(self.group("preview").panels, ["preview"])
        self.assertTrue(self.pn["preview"].isVisible() and self.pn["library"].isVisible() and self.pn["timeline"].isVisible())
        self.assertFalse(self.pn["assets"].isVisible())                      # (behind the front tab)
        self.assertFalse(self.gw("preview").bar.isVisible())                 # (one panel: no tabs)
        self.assertTrue(self.gw("library").bar.isVisible())

    def test_scopes_closed_then_beside_the_properties(self):
        self.assertTrue(self.pn["scopes"].user_closed)                      # (示波器: opened from the 視窗 menu)
        self.pn.show("scopes")
        self.assertIn("inspector", self.pn.layout.group_of("scopes").panels)

    def test_design_layout_closes_some(self):
        self.pn.arrange("design")
        self.assertEqual(sorted(self.pn.closed()), ["beats", "curves", "keysheet", "scopes", "subtitle_list", "subtitles", "timeline", "track", "transitions"])
        self.assertEqual(self.group("tools").panels, ["tools"])              # (the tool bar is the 製圖 layout's own)
        self.assertEqual(self.group("layers").panels, ["layers"])
        self.assertEqual(self.group("nodes").panels, ["nodes"])
        self.assertFalse(self.pn["curves"].isVisible())
        self.assertTrue(self.pn["compounds"].isVisible())
        self.assertIsNone(self.group("curves"))

    def test_tool_bar_belongs_to_the_design_layout(self):
        self.assertTrue(self.pn["tools"].user_closed)                       # (一般剪片 has none)
        self.assertIsNone(self.group("tools"))
        state, closed = self.pn.state(), self.pn.closed()
        self.pn.arrange("design")
        self.assertFalse(self.pn["tools"].user_closed)
        self.assertTrue(self.pn.restore(state, [k for k in closed if k != "tools"]))   # (a layout saved before it existed)
        QApplication.processEvents()
        self.assertTrue(self.pn["tools"].user_closed)
        self.pn.show("tools")                                                # 視窗 menu: beside the picture
        QApplication.processEvents()
        self.assertEqual(self.pn.layout.group_of("tools").panels, ["tools"])
        self.assertTrue(self.pn["tools"].isVisible())

    def test_tool_bar_stands_or_lies_by_where_it_is(self):
        seen = []
        lbl = self.pn["tools"].widget()
        lbl.set_lying = seen.append
        self.pn.arrange("design")
        QApplication.processEvents()
        gw = self.gw("tools")
        self.assertEqual(seen[-1], True)                                      # (in 製圖 it lies above the picture: as thin as it goes)
        self.assertLessEqual(gw.maximumHeight(), 52)
        self.assertGreater(gw.maximumWidth(), 1000)
        self.assertLessEqual(self.pn["tools"].height(), 52)
        self.assertTrue(gw.title.grip)
        self.pn.layout.put(["tools"], self.group("assets"), "left")            # in a column beside others: standing
        self.pn.rebuild()
        QApplication.processEvents()
        gw = self.gw("tools")
        self.assertEqual(seen[-1], False)
        self.assertLessEqual(gw.maximumWidth(), 52)
        self.assertGreater(gw.maximumHeight(), 600)
        self.pn.layout.put(["tools"], self.group("inspector"), "center")      # in the tabs of others: as any panel
        self.pn.rebuild()
        QApplication.processEvents()
        self.assertFalse(self.gw("inspector").title.grip)
        self.assertGreater(self.gw("inspector").maximumHeight(), 1000)

    def test_unusable_side_panel_keeps_its_tab_and_says_so(self):
        self.pn.set_usable("mask", False)
        self.assertIn("mask", self.group("inspector").panels)
        self.assertEqual(self.pn["mask"].stack.currentIndex(), 1)
        self.pn.set_usable("mask", True)
        self.assertEqual(self.pn["mask"].stack.currentIndex(), 0)

    def test_closed_on_purpose_stays_closed_and_comes_back_beside_its_tabs(self):
        self.pn.close("beats")
        self.assertTrue(self.pn["beats"].user_closed)
        self.assertNotIn("beats", self.group("inspector").panels)
        self.pn.set_usable("beats", True)
        self.assertFalse(self.pn["beats"].isVisible())
        self.pn.show("beats")
        QApplication.processEvents()
        self.assertFalse(self.pn["beats"].user_closed)
        self.assertIn("beats", self.group("inspector").panels)
        self.assertTrue(self.pn["beats"].isVisible())                        # (in front)

    def test_a_group_closed_wholly_comes_back_at_the_edge(self):
        for k in ("preview",):
            self.pn.close(k)
        self.assertEqual(len(self.pn.layout.root.children[0].children), 2)
        self.pn.show("preview")
        QApplication.processEvents()
        self.assertTrue(self.pn["preview"].isVisible())

    def test_state_round_trip_with_sizes_and_a_floating_group(self):
        self.pn.float_dock(self.pn["curves"])
        self.pn.close("subtitles")
        self.pn.set_usable("mask", False)                # (says it has nothing to show: not saved as closed)
        QApplication.processEvents()
        state, closed = self.pn.state(), self.pn.closed()
        self.assertEqual(closed, ["tools", "subtitles", "scopes", "track", "layers"])
        self.pn.arrange("design")
        self.assertTrue(self.pn.restore(state, closed))
        QApplication.processEvents()
        self.assertTrue(self.pn["curves"].isFloating())
        self.assertTrue(self.pn["subtitles"].user_closed)
        self.assertIn("mask", self.group("inspector").panels)
        self.assertFalse(self.pn.restore(b"nonsense", []))
        self.assertTrue(self.pn.restore(b"\x00\x01 an old layout of Qt's", []))      # (kept as it was)

    def test_dragged_splitters_are_kept(self):
        self.pn.root_widget.setSizes([200, 700])
        QApplication.processEvents()
        state = self.pn.state()
        self.pn.arrange("design")
        self.pn.restore(state, [])
        QApplication.processEvents()
        h = self.pn.root_widget.sizes()
        self.assertLess(h[0] / sum(h), 0.4)

    def test_a_layout_saved_without_a_panel_gets_it_in_its_kinds_tabs(self):
        lay = self.pn.layout.copy() if hasattr(self.pn.layout, "copy") else None
        lay = dockmodel.loads(dockmodel.dumps(self.pn.layout))
        lay.remove(["rack"])
        self.assertTrue(self.pn.restore(dockmodel.dumps(lay), []))
        self.assertIn("rack", self.group("inspector").panels)

    def test_fullscreen_panel_restores_the_original_layout(self):
        self.pn.float_dock(self.pn["curves"])
        self.pn.close("subtitles")
        QApplication.processEvents()
        before, closed = self.pn.state(), self.pn.closed()
        self.pn.toggle_fullscreen("nodes")
        QApplication.processEvents()
        self.assertEqual([k for k, d in self.pn.docks.items() if d.isVisible()], ["nodes"])
        self.assertGreater(self.pn["nodes"].width(), self.win.width() * 0.9)
        self.pn.toggle_fullscreen("nodes")
        QApplication.processEvents()
        self.assertEqual(self.pn.state(), before)
        self.assertEqual(self.pn.closed(), closed)
        self.pn.toggle_maximized(self.pn["preview"])                       # (any panel, and the ` key's toggle)
        QApplication.processEvents()
        self.assertEqual([k for k, d in self.pn.docks.items() if d.isVisible()], ["preview"])
        self.pn.toggle_maximized()
        QApplication.processEvents()
        self.assertEqual(self.pn.state(), before)

    def test_fullscreen_panel_moves_no_widget(self):
        parents = {k: d.parentWidget() for k, d in self.pn.docks.items()}
        widgets = set(self.pn.groupw.values())
        self.pn.toggle_fullscreen("nodes")
        QApplication.processEvents()
        self.assertEqual({k: d.parentWidget() for k, d in self.pn.docks.items()}, parents)
        self.pn.toggle_fullscreen("nodes")
        QApplication.processEvents()
        self.assertEqual({k: d.parentWidget() for k, d in self.pn.docks.items()}, parents)
        self.assertEqual(set(self.pn.groupw.values()), widgets)

    def test_another_layout_takes_over_the_group_widgets(self):
        preview = self.pn["preview"].parentWidget()
        state, closed = self.pn.state(), self.pn.closed()
        self.pn.arrange("design")
        self.pn.restore(state, closed)
        QApplication.processEvents()
        self.assertIs(self.pn["preview"].parentWidget(), preview)
        self.assertTrue(self.pn["preview"].isVisible() and self.pn["timeline"].isVisible())

    def test_side_panel_in_use(self):
        got = []
        self.pn.activeChanged.connect(got.append)
        self.gw("inspector").bar.setCurrentIndex(self.group("inspector").panels.index("mask"))     # its tab picked
        QApplication.processEvents()
        self.assertEqual(self.pn.active, "mask")
        self.assertTrue(self.pn.is_active("mask"))
        self.pn.float_dock(self.pn["inspector"])                         # side by side: the pointer coming into it picks it
        QApplication.processEvents()
        self.pn.eventFilter(self.pn["inspector"].stack.widget(0), QEvent(QEvent.Enter))
        self.assertEqual(self.pn.active, "inspector")
        self.assertIn("mask", got)

    # -- dragging ---------------------------------------------------------------------------------------
    def _drag(self, widget, start, *stops):
        """Press at start (in widget), move through stops (window coordinates), release at the last."""
        QTest.mousePress(widget, Qt.LeftButton, Qt.NoModifier, start)
        for at in stops:
            QTest.mouseMove(widget, widget.mapFromGlobal(self.win.mapToGlobal(at)))
        QTest.mouseRelease(widget, Qt.LeftButton, Qt.NoModifier, widget.mapFromGlobal(self.win.mapToGlobal(stops[-1])))
        QTest.qWait(20)

    def test_panels_that_stay_in_their_group_are_not_moved(self):
        shown = []
        for k in ("preview", "timeline"):
            self.pn[k].visibilityChanged.connect(lambda on, k=k: shown.append(k))
        self.pn.close("beats")                                           # (a tab of the inspector's group)
        self.pn.show("beats")
        self.pn.float_dock(self.pn["nodes"])
        self.pn.dock_back(self.group("nodes"))
        self.pn.drop(["assets"], self.group("inspector"), "center")      # (a tab of the library's group into the inspector's)
        QApplication.processEvents()
        self.assertEqual(shown, [])

    def test_a_group_dragged_by_its_title_goes_where_its_button_says(self):
        for zone, check in (("center", lambda: self.group("preview") is self.group("inspector")),
                            ("left", lambda: self.pn.groupw[self.group("preview")].mapTo(self.win, QPoint(0, 0)).x()
                             < self.pn.groupw[self.group("inspector")].mapTo(self.win, QPoint(0, 0)).x()),
                            ("bottom", lambda: self.pn.groupw[self.group("preview")].mapTo(self.win, QPoint(0, 0)).y()
                             > self.pn.groupw[self.group("inspector")].mapTo(self.win, QPoint(0, 0)).y())):
            self.pn.arrange("edit")
            QApplication.processEvents()
            title = self.gw("preview").title
            QTest.mousePress(title, Qt.LeftButton, Qt.NoModifier, QPoint(40, 8))
            QTest.mouseMove(title, QPoint(60, 20))
            self.assertIsNotNone(self.pn.drag)                           # (the targets are up while dragging)
            ov = self.pn.drag[1]
            ov.update_pointer(ov.rects[self.group("inspector")].center())
            end = title.mapFromGlobal(self.win.mapToGlobal(ov.cross(ov.rects[self.group("inspector")])[zone].center()))
            QTest.mouseMove(title, end)
            self.assertEqual(ov.hover[0], zone)
            QTest.mouseRelease(title, Qt.LeftButton, Qt.NoModifier, end)
            QApplication.processEvents()
            self.assertIsNone(self.pn.drag)
            self.assertTrue(check(), zone)
            self.assertEqual(self.group("inspector").panels[:3], ["inspector", "effects", "mask"])      # (its tabs stayed with it)

    def test_dropping_at_the_edge_of_the_window(self):
        title = self.gw("preview").title
        QTest.mousePress(title, Qt.LeftButton, Qt.NoModifier, QPoint(40, 8))
        QTest.mouseMove(title, QPoint(60, 20))
        ov = self.pn.drag[1]
        end = title.mapFromGlobal(self.win.mapToGlobal(ov.edges()["left"].center()))
        QTest.mouseMove(title, end)
        QTest.mouseRelease(title, Qt.LeftButton, Qt.NoModifier, end)
        QApplication.processEvents()
        self.assertEqual(self.pn.layout.root.orient, dockmodel.H)
        self.assertEqual(self.pn.layout.root.children[0].panels, ["preview"])
        self.assertEqual(self.pn.groupw[self.pn.layout.root.children[0]].mapTo(self.win, QPoint(0, 0)).x(), 0)

    def test_the_strip_along_a_panels_edge_docks_there_and_the_middle_tabs(self):
        title = self.gw("preview").title
        QTest.mousePress(title, Qt.LeftButton, Qt.NoModifier, QPoint(40, 8))
        QTest.mouseMove(title, QPoint(60, 20))
        ov = self.pn.drag[1]
        r = ov.rects[self.group("inspector")]
        ov.update_pointer(QPoint(r.left() + r.width() // 2, r.bottom() - 6))
        self.assertEqual(ov.hover[0], "bottom")
        ov.update_pointer(QPoint(r.center().x() - 60, r.center().y() - 60))
        self.assertEqual(ov.hover, ("center", self.group("inspector")))           # (the middle of a group: its tabs)
        ov.update_pointer(QPoint(5, ov.rects[self.group("library")].center().y()))
        self.assertEqual(ov.hover[0], "edge-left")
        self.pn.end_drag()
        QTest.mouseRelease(title, Qt.LeftButton, Qt.NoModifier, QPoint(60, 20))

    def test_a_tab_dragged_out_of_its_bar_leaves_its_group_and_over_no_target_floats(self):
        gw = self.gw("inspector")
        bar = gw.bar
        i = self.group("inspector").panels.index("mask")
        at = bar.tabRect(i).center()
        r = self.pn.groupw[self.group("library")]
        mid = QPoint(-60, -60)                                           # (outside the window)
        self._drag(bar, at, bar.mapTo(self.win, at) + QPoint(0, 40), mid)
        self.assertNotIn("mask", self.group("inspector").panels)
        self.assertTrue(self.pn["mask"].isFloating())
        self.assertEqual(self.group("mask").panels, ["mask"])

    def test_the_empty_part_of_a_tab_bar_takes_the_whole_group_and_it_floats_together(self):
        self.pn.root_widget.widget(0).setSizes([300, 400, 700])                  # (room past the last tab)
        QApplication.processEvents()
        gw = self.gw("inspector")
        bar = gw.bar
        empty = QPoint(bar.width() - 3, bar.height() // 2)
        self.assertLess(bar.tabAt(empty), 0)
        r = self.pn.groupw[self.group("library")]
        mid = QPoint(-60, -60)
        self._drag(bar, empty, bar.mapTo(self.win, empty) + QPoint(-40, 40), mid)
        g = self.pn.layout.group_of("inspector")
        self.assertIsNotNone(self.pn.layout.float_of(g))
        self.assertEqual(set(g.panels), set(SIDE))                       # (all of them, in one window)
        self.assertTrue(self.pn.windows[self.pn.layout.float_of(g)].isVisible())

    def test_a_floating_group_comes_back_by_its_button_into_its_kinds_tabs(self):
        self.pn.float_dock(self.pn["effects"])
        QApplication.processEvents()
        self.assertTrue(self.pn["effects"].isFloating())
        self.assertNotIn("effects", self.group("inspector").panels)
        g = self.group("effects")
        self.pn.groupw[g].title.buttons["float"].click()
        QApplication.processEvents()
        self.assertFalse(self.pn["effects"].isFloating())
        self.assertIn("effects", self.group("inspector").panels)

    def _dnd(self, keys, source, overlay_of, at):
        """Qt's drag of keys out of a floating window, dropped at `at` (in overlay_of's widget), as the system would send it."""
        from PySide6.QtCore import QMimeData, QPointF
        from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
        from kiasecut.ui.docks import MIME
        self.pn.targets_up(keys, source)
        ov = next(o for o in self.pn.dnd["overlays"] if o.parentWidget() is overlay_of)
        self.assertNotIn(source, [o.parentWidget() for o in self.pn.dnd["overlays"]])
        mime = QMimeData()
        mime.setData(MIME, ",".join(keys).encode())
        QApplication.sendEvent(ov, QDragEnterEvent(QPointF(at), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        move = QDragMoveEvent(QPointF(at), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(ov, move)
        QApplication.sendEvent(ov, QDropEvent(QPointF(at), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.pn.targets_down()
        QApplication.processEvents()
        return move.isAccepted()

    def test_a_floating_windows_tab_dragged_onto_the_main_window_docks_there(self):
        self.pn.float_dock(self.pn["effects"])
        QApplication.processEvents()
        fw = self.pn.windows[self.pn.layout.float_of(self.group("effects"))]
        r = self.pn.groupw[self.group("preview")]
        at = r.mapTo(self.win, QPoint(r.width() // 2, r.height() // 2))       # (the middle of the preview: its tabs)
        self.assertTrue(self._dnd(["effects"], fw, self.win, at))
        self.assertIn("effects", self.group("preview").panels)
        self.assertFalse(self.pn["effects"].isFloating())
        self.assertEqual(self.pn.windows, {})
        self.assertIsNone(self.pn.dnd)

    def test_a_floating_group_dragged_onto_another_floating_window_joins_its_tabs(self):
        self.pn.float_dock(self.pn["effects"])
        self.pn.float_dock(self.pn["mask"])
        QApplication.processEvents()
        a = self.pn.windows[self.pn.layout.float_of(self.group("effects"))]
        b = self.pn.windows[self.pn.layout.float_of(self.group("mask"))]
        self.assertTrue(self._dnd(["mask"], b, a, QPoint(a.width() // 2, a.height() // 2)))
        self.assertEqual(self.group("effects").panels, ["effects", "mask"])
        self.assertEqual(len(self.pn.windows), 1)

    def test_a_floating_windows_tab_dropped_on_no_target_floats_alone(self):
        self.pn.float_group(self.group("inspector"))
        QApplication.processEvents()
        g = self.group("inspector")
        fw = self.pn.windows[self.pn.layout.float_of(g)]
        self.pn.targets_up(["mask"], fw)
        self.pn.targets_down()                                           # (let go over nothing)
        QApplication.processEvents()
        self.assertNotIn("mask", g.panels)
        self.assertEqual(self.group("mask").panels, ["mask"])
        self.assertTrue(self.pn["mask"].isFloating())
        self.assertEqual(len(self.pn.windows), 2)

    def test_a_floating_windows_title_drags_its_group_and_its_top_strip_moves_it(self):
        self.pn.float_group(self.group("inspector"))
        QApplication.processEvents()
        g = self.group("inspector")
        fw = self.pn.windows[self.pn.layout.float_of(g)]
        out, moved = [], []
        self.pn.drag_out = lambda keys, src: out.append(keys)
        fw.start_move = lambda e: moved.append(1) or False
        self._drag(fw.gw.title, QPoint(40, 8), fw.gw.title.mapTo(self.win, QPoint(40, 8)) + QPoint(30, 30))
        self.assertEqual(out, [g.front_first()])                         # (the title: a drag to a drop target)
        self.assertEqual(moved, [])
        QTest.mousePress(fw.strip, Qt.LeftButton, Qt.NoModifier, QPoint(20, 5))
        QTest.mouseRelease(fw.strip, Qt.LeftButton, Qt.NoModifier, QPoint(20, 5))
        self.assertEqual(moved, [1])                                     # (the strip: the window moves)
        QTest.mouseDClick(fw.strip, Qt.LeftButton, Qt.NoModifier, QPoint(20, 5))
        QApplication.processEvents()
        self.assertFalse(self.pn["inspector"].isFloating())

    def test_a_node_panel_put_back_does_not_cover_the_timeline(self):
        self.pn.float_dock(self.pn["nodes"])
        self.pn.dock_back(self.group("nodes"))
        QApplication.processEvents()
        self.assertEqual(self.group("timeline").panels, ["timeline", "keysheet", "subtitle_list", "nodes"])
        self.assertEqual(self.group("timeline").current, "timeline")
        self.assertTrue(self.pn["timeline"].isVisible())

    def test_right_click_on_a_title_or_tab_asks_for_the_panel_menu(self):
        shown = []
        self.pn.show_menu = lambda dock, pos: shown.append(dock.key)
        from PySide6.QtGui import QContextMenuEvent
        title = self.gw("preview").title
        QApplication.sendEvent(title, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), title.mapToGlobal(QPoint(5, 5))))
        self.assertEqual(shown, ["preview"])
        bar = self.gw("inspector").bar
        i = self.group("inspector").panels.index("mask")
        QApplication.sendEvent(bar, QContextMenuEvent(QContextMenuEvent.Mouse, bar.tabRect(i).center(), bar.mapToGlobal(bar.tabRect(i).center())))
        self.assertEqual(shown[-1], "mask")

    def test_a_panel_with_tall_contents_does_not_hold_its_group_up(self):
        tall = QLabel("tall")
        tall.setMinimumHeight(640)                                       # (the 關鍵幀 panel wanted 636 px, and no timeline group could be made lower)
        self.pn["keysheet"].stack.addWidget(tall)
        self.assertLess(self.pn["keysheet"].minimumSizeHint().height(), 200)

    def test_the_group_title_names_the_panel_in_front_and_a_tab_switch_updates_it(self):
        gw = self.gw("inspector")
        self.assertEqual(gw.title.label.text(), "屬性")
        gw.bar.setCurrentIndex(self.group("inspector").panels.index("effects"))
        self.assertEqual(gw.title.label.text(), "效果")
        self.assertEqual(self.group("inspector").current, "effects")


class EscCancelsDragTests(unittest.TestCase):
    def test_esc_ends_a_drag_of_panels_and_the_release_after_it_drops_nothing(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from kiasecut.ui import docks
        pn = docks.Panels.__new__(docks.Panels)
        ended = []
        pn.drag, pn.dnd = ("keys", None, None, None), None
        pn.end_drag = lambda *a: (ended.append(1), setattr(pn, "drag", None))
        esc = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
        self.assertTrue(pn._esc(None, esc))
        self.assertEqual(ended, [1])
        self.assertFalse(pn._esc(None, esc))                         # (nothing dragged: the key is not ours)
        pn.dnd = {"keys": [], "overlays": [], "to": None}
        self.assertFalse(pn._esc(None, esc))                         # (Qt's drag cancels itself: told, not taken)
        self.assertTrue(pn.dnd["cancelled"])
        other = QKeyEvent(QEvent.KeyPress, Qt.Key_A, Qt.NoModifier)
        pn.dnd = {"keys": [], "overlays": [], "to": None}
        self.assertFalse(pn._esc(None, other))
        self.assertNotIn("cancelled", pn.dnd)


if __name__ == "__main__":
    unittest.main()
