"""The 按鍵行為 page (ui/mouse_editor.py): a built-in set is not changed (the first change makes one of the user's), rows are
added, changed and removed, two rows for one press are marked, 按這裡測試 says which binding fires, the drawing picks a
button, and OK writes the sets and puts the one chosen in use."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import mousemap  # noqa: E402
from kiasecut.mousemap import B  # noqa: E402
from kiasecut.ui.mouse_editor import ACTION, AREA, GESTURE, MARK, MODS, MouseEditor  # noqa: E402

APP = QApplication.instance() or QApplication([])
NONE = Qt.KeyboardModifier.NoModifier


class Store:
    def __init__(self, **values):
        self.values = dict(values)

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mouse-page-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(mousemap.state.set, mousemap.BUILTIN, mousemap.default())
        self.store = Store()
        self.addCleanup(setattr, MouseEditor, "clip", [])
        self.ed = self.make()

    def make(self):
        ed = MouseEditor(self.root, self.store)
        ed._ask_name = lambda *_a: "Mine"
        ed.resize(760, 640)
        ed.show()
        QTest.qWaitForWindowExposed(ed)
        self.addCleanup(ed.close)
        return ed

    def click(self, r, col, mods=NONE, button=Qt.LeftButton, at=None):
        """A click on the cell in row r of the table (at: a place in the viewport instead of the cell's left)."""
        table = self.ed.table
        pos = at if at is not None else table.visualRect(table.model().index(r, col)).topLeft() + QPoint(6, 6)
        QTest.mouseClick(table.viewport(), button, mods, pos)

    def test_the_rows_are_drawn_not_made_of_boxes(self):
        """(a box in every cell made the page slow to open, to pick a row in and to scroll)"""
        self.ed.pick_button(None)
        table = self.ed.table
        self.assertGreater(table.rowCount(), 12)
        for r in range(table.rowCount()):
            self.assertTrue(all(table.cellWidget(r, col) is None for col in range(table.columnCount())))
            self.assertTrue(table.item(r, AREA).text() and table.item(r, GESTURE).text() and table.item(r, ACTION).text())
        b = self.ed.rows()[self.ed.shown[0]]
        self.assertEqual(table.item(0, MODS).data(Qt.UserRole), ",".join(sorted(b.mods)))

    def test_a_click_on_a_cell_opens_its_choices_and_one_is_taken(self):
        self.ed.pick_button("middle")
        i = self.ed.shown[1]
        self.click(1, ACTION)
        menu = self.ed.cell_menu
        self.assertIsNotNone(menu)
        self.assertEqual([a.text() for a in menu.actions() if a.isChecked()], [self.ed.table.item(1, ACTION).text()])
        self.assertEqual([a.text() for a in menu.actions()], [t for _v, t in self.ed.action_choices(self.ed.rows()[i])])
        next(a for a in menu.actions() if a.text() == "不做事").trigger()
        menu.close()
        self.assertEqual(self.ed.rows()[i].action, "none")
        self.assertEqual(self.ed.table.item(1, ACTION).text(), "不做事")
        self.ed.choose(1, AREA, "preview")
        self.assertEqual(self.ed.rows()[i].area, "preview")

    def test_a_click_on_a_key_cap_turns_it(self):
        self.ed.pick_button("middle")
        i = self.ed.shown[0]
        was = self.ed.rows()[i].mods
        self.click(0, MODS, at=self.ed.cap_rects(0)["alt"].center())
        self.assertEqual(self.ed.rows()[i].mods, was ^ {"alt"})
        self.click(0, MODS, at=self.ed.cap_rects(0)["alt"].center())
        self.assertEqual(self.ed.rows()[i].mods, was)
        last = self.ed.cap_rects(0)["meta"]
        self.click(0, MODS, at=QPoint(last.right() + 3, last.center().y()))       # (beside the key caps: nothing)
        self.assertEqual(self.ed.rows()[i].mods, was)

    def test_starts_on_kiasecut_default(self):
        self.assertEqual((self.ed.active, self.ed.rows()), (mousemap.BUILTIN, mousemap.default()))
        self.assertEqual(self.ed.table.rowCount(), len(mousemap.default()))

    def test_a_change_to_a_built_in_set_makes_ones_own(self):
        self.ed.use("preset:blender")
        self.ed.change(0, action="none")
        self.assertEqual(self.ed.active, "user:Mine")
        self.assertEqual(self.ed.rows()[0].action, "none")
        self.assertEqual(mousemap.preset_rows("preset:blender")[1:], self.ed.rows()[1:])
        self.assertNotEqual(mousemap.preset_rows("preset:blender")[0].action, "none")      # (the preset as it was)

    def test_no_name_no_change(self):
        self.ed._ask_name = lambda *_a: None
        self.ed.change(0, action="none")
        self.assertEqual((self.ed.active, self.ed.rows()), (mousemap.BUILTIN, mousemap.default()))

    def test_add_change_remove_and_the_conflict_mark(self):
        self.ed.pick_button("back")
        self.assertEqual(self.ed.table.rowCount(), 0)
        self.ed.add_row()
        self.ed.add_row()
        self.assertEqual(self.ed.table.rowCount(), 2)
        marks = [self.ed.table.item(r, MARK).text() for r in range(2)]
        self.assertEqual(marks, ["●", "●"])                        # (the same press twice)
        i = self.ed.shown[1]
        self.ed.change(i, mods=frozenset({"ctrl"}))
        self.assertEqual([self.ed.table.item(r, MARK).text() for r in range(2)], ["", ""])
        self.ed.change(self.ed.shown[0], action="remap:middle")
        self.assertEqual(self.ed.rows()[self.ed.shown[0]], B("all", "back", "", "drag", "remap:middle"))
        self.ed.table.selectRow(1)
        self.ed.remove_row()
        self.assertEqual(self.ed.table.rowCount(), 1)

    def test_an_action_that_does_not_fit_becomes_nothing(self):
        i = next(n for n, b in enumerate(self.ed.rows()) if b.area == "timeline" and b.button == "wheel")
        self.ed.change(i, area="panel")                            # (a panel does not zoom with the wheel)
        self.assertEqual(self.ed.rows()[i].action, "none")
        self.ed.change(i, button="middle")                         # (a wheel's gesture is no gesture of a button)
        self.assertEqual(self.ed.rows()[i].gesture, "drag")

    def test_action_choices_fit_the_area(self):
        texts = lambda b: [v for v, _t in self.ed.action_choices(b)]
        self.assertIn("orbit", texts(B("view3d", "middle", "", "drag", "pan")))
        self.assertNotIn("orbit", texts(B("timeline", "middle", "", "drag", "pan")))
        self.assertNotIn("remap:middle", texts(B("all", "middle", "", "click", "none")))
        self.assertIn("remap:middle", texts(B("all", "back", "", "drag", "none")))

    def test_a_command_is_picked(self):
        self.ed._pick_command = lambda current: "edit.undo"
        self.ed.pick_button("forward")
        self.ed.add_row()
        self.ed._action_picked(self.ed.shown[0], mousemap.COMMAND)
        self.assertEqual(self.ed.rows()[self.ed.shown[0]].action, "cmd:edit.undo")
        self.assertEqual(self.ed.table.item(0, ACTION).text(), "指令：復原")

    def test_the_test_pad_says_what_fires(self):
        self.ed.test_area.setCurrentIndex(self.ed.test_area.findData("timeline"))
        QTest.mousePress(self.ed.pad, Qt.MiddleButton, Qt.ControlModifier, QPoint(20, 20))
        self.assertEqual(self.ed.pad.label.text(), "時間線：Ctrl+中鍵 拖曳 → 縮放畫面")
        QTest.mouseRelease(self.ed.pad, Qt.MiddleButton, Qt.ControlModifier, QPoint(20, 20))
        self.assertEqual(self.ed.pad.label.text(), "時間線：Ctrl+中鍵 拖曳 → 縮放畫面")      # (no click of its own)
        QTest.mouseClick(self.ed.pad, Qt.BackButton, NONE, QPoint(20, 20))
        self.assertIn("沒有設定", self.ed.pad.label.text())

    def test_the_test_pad_sees_a_remapped_button_as_itself(self):
        from kiasecut.ui import mousebind
        mousebind.install()
        mousemap.state.set("user:x", mousemap.default() + [B("all", "back", "", "drag", "remap:middle")])
        QTest.mousePress(self.ed.pad, Qt.BackButton, NONE, QPoint(20, 20))
        QTest.mouseRelease(self.ed.pad, Qt.BackButton, NONE, QPoint(20, 20))
        self.assertIn("側鍵 1", self.ed.pad.label.text())

    def test_the_drawing_picks_a_button(self):
        got = []
        self.ed.mouse.picked.connect(got.append)
        for b, rect in self.ed.mouse.legend():
            QTest.mouseClick(self.ed.mouse, Qt.LeftButton, NONE, rect.center().toPoint())
        self.assertEqual(got, [None] + list(mousemap.BUTTON_IDS))
        shapes, _body = self.ed.mouse.shapes()
        QTest.mouseClick(self.ed.mouse, Qt.LeftButton, NONE, shapes["right"].boundingRect().center().toPoint() + QPoint(4, 4))
        self.assertEqual(got[-1], "right")
        QTest.mouseClick(self.ed.mouse, Qt.ForwardButton, NONE, shapes["left"].boundingRect().center().toPoint())
        self.assertEqual(got[-1], "forward")                       # (a real button pressed on the drawing: that one)
        self.assertTrue(all(b.button == "forward" for b in (self.ed.rows()[i] for i in self.ed.shown)))

    def test_ok_writes_and_uses_the_set(self):
        self.ed.pick_button("back")
        self.ed.add_row()
        self.ed.change(self.ed.shown[0], action="remap:middle")
        self.ed.commit()
        self.assertEqual(self.store.values[mousemap.SETTING], "user:Mine")
        self.assertEqual(mousemap.state.key, "user:Mine")
        self.assertIn(B("all", "back", "", "drag", "remap:middle"), mousemap.rows())
        self.assertEqual(mousemap.read(mousemap.folder_in(self.root), "Mine")[0], self.ed.rows())
        again = self.make()                                         # (opened again: the set chosen)
        self.assertEqual((again.active, again.rows()), ("user:Mine", self.ed.rows()))
        again.delete = lambda: (again.sets.pop("Mine"), again.use(mousemap.BUILTIN))
        again.delete()
        again.commit()
        self.assertEqual(mousemap.list_user(mousemap.folder_in(self.root)), [])
        self.assertEqual(mousemap.state.key, mousemap.BUILTIN)

    def test_export_and_import(self):
        self.ed.use("preset:premiere")
        path = os.path.join(self.root, "x.json")
        self.ed.export_file(path)
        self.ed.import_file(path)
        self.assertEqual(self.ed.active, "user:Premiere _ Resolve")
        self.assertEqual(self.ed.rows(), mousemap.preset_rows("preset:premiere"))

    def test_reset_goes_back_to_the_default(self):
        self.ed.use("preset:lunacy")
        self.ed.reset_btn.click()
        self.assertEqual(self.ed.active, mousemap.BUILTIN)
        self.assertFalse(self.ed.reset_btn.isEnabled())


    # --- 多選、複製、貼上 ------------------------------------------------------------------------------------------
    def middle_rows(self):
        return [b for b in self.ed.rows() if b.button == "middle"]

    def test_ctrl_and_shift_click_on_the_cells_pick_many_rows(self):
        self.ed.pick_button("middle")
        n = self.ed.table.rowCount()
        self.assertGreaterEqual(n, 3)
        last = self.ed.cap_rects(0)["meta"]
        self.click(0, MODS, at=QPoint(last.right() + 3, last.center().y()))       # (beside the key caps)
        self.assertEqual(self.ed.picked(), [0])
        self.ed.cell_menu = None
        self.click(2, ACTION, Qt.ControlModifier)
        self.assertEqual(self.ed.picked(), [0, 2])
        self.click(2, ACTION, Qt.ControlModifier)
        self.assertEqual(self.ed.picked(), [0])
        self.click(n - 1, ACTION, Qt.ShiftModifier)
        self.assertEqual(self.ed.picked(), [0] + list(range(2, n)))  # (from the row clicked last, added to what was picked: as Qt's lists do)
        self.assertIsNone(self.ed.cell_menu)                       # (Ctrl / Shift + click: the row, not the choices)
        was = self.ed.rows()[self.ed.shown[1]].mods
        self.click(1, MODS, Qt.ControlModifier, at=self.ed.cap_rects(1)["alt"].center())
        self.assertEqual(self.ed.rows()[self.ed.shown[1]].mods, was)      # (a key cap Ctrl+clicked: the row, not the key)
        self.assertEqual(self.ed.picked(), list(range(n)))
        self.assertEqual(self.ed.active, mousemap.BUILTIN)        # (picking changes nothing)

    def test_copy_all_of_the_middle_button_onto_side_button_1(self):
        self.ed.pick_button("middle")
        self.ed.table.selectAll()
        self.ed.table.setFocus()
        QTest.keyClick(self.ed.table, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(self.ed.clip, self.middle_rows())
        self.ed.pick_button("back")
        QTest.keyClick(self.ed.table, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(self.ed.active, "user:Mine")              # (a built-in set: one's own first)
        back = [b for b in self.ed.rows() if b.button == "back"]
        self.assertEqual(back, [b._replace(button="back") for b in self.middle_rows()])
        self.assertEqual(self.ed.picked(), list(range(len(back))))      # (the rows pasted are picked)
        self.assertEqual(len(self.ed.rows()), len(mousemap.default()) + len(back))

    def test_paste_onto_a_button_from_the_menu_and_the_conflict_mark(self):
        self.ed.use("preset:blender")
        self.ed.pick_button("middle")
        self.ed._pick_rows([0])
        self.ed._row_menu(QPoint(5, 5))
        menu = self.ed.row_menu
        acts = {a.text(): a for a in menu.actions()}
        acts["複製"].trigger()
        menu.close()
        one = self.ed.clip[0]
        self.ed._row_menu(QPoint(5, 5))
        to = next(a.menu() for a in self.ed.row_menu.actions() if a.menu())
        next(a for a in to.actions() if a.text() == "側鍵 2").trigger()
        self.ed.row_menu.close()
        self.assertEqual(self.ed.button, "forward")                # (the drawing shows the button pasted onto)
        self.assertEqual(self.ed.rows()[-1], one._replace(button="forward"))
        self.ed.paste_rows()                                        # (the same again: the same press twice)
        marks = [self.ed.table.item(r, MARK).text() for r in range(self.ed.table.rowCount())]
        self.assertEqual(marks[-2:], ["●", "●"])

    def test_a_row_pasted_on_the_wheel_fits_it(self):
        self.ed.pick_button("middle")
        self.ed._pick_rows([0])
        self.ed.copy_rows()
        one = self.ed.clip[0]
        self.ed.paste_rows("wheel")
        got = self.ed.rows()[-1]
        self.assertEqual((got.area, got.button, got.mods, got.gesture), (one.area, "wheel", one.mods, "wheel"))
        self.assertTrue(mousemap.valid(got))
        self.ed.paste_rows("back")                                   # (Side 1 cannot act as itself)
        self.assertTrue(mousemap.valid(self.ed.rows()[-1]))

    def test_paste_with_everything_shown_keeps_each_rows_button(self):
        self.ed.pick_button("middle")
        self.ed.table.selectAll()
        self.ed.copy_rows()
        self.ed.pick_button(None)
        self.ed.paste_rows()
        self.assertEqual(self.ed.rows()[-len(self.ed.clip):], self.ed.clip)

    def test_remove_takes_every_row_picked(self):
        self.ed.pick_button("middle")
        n = self.ed.table.rowCount()
        self.ed._pick_rows([0, 1])
        self.ed.remove_row()
        self.assertEqual(self.ed.table.rowCount(), n - 2)

    def test_the_menu_comes_up_over_a_cell(self):
        from PySide6.QtGui import QContextMenuEvent
        self.ed.pick_button("middle")
        table = self.ed.table
        pos = table.visualRect(table.model().index(1, ACTION)).topLeft() + QPoint(5, 5)
        QTest.mousePress(table.viewport(), Qt.RightButton, NONE, pos)
        self.assertEqual(self.ed.picked(), [1])
        self.ed.row_menu = None
        APP.sendEvent(table.viewport(), QContextMenuEvent(QContextMenuEvent.Mouse, pos, table.viewport().mapToGlobal(pos)))
        self.assertIsNotNone(self.ed.row_menu)
        self.ed.row_menu.close()


if __name__ == "__main__":
    unittest.main()
