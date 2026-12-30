"""Menus and lists with many entries (ui/bigcombo.py, ui/searchbox.py): a search box over a list with a scroll bar of its own."""
import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QListWidgetItem, QMainWindow, QMenu  # noqa: E402

from kiasecut import fx, menugroups  # noqa: E402
from kiasecut.ui import bigcombo, searchbox, winmenu  # noqa: E402
from kiasecut.ui.dropdown import CLOSE_MS  # noqa: E402
from kiasecut.ui.groupmenu import GroupMenu  # noqa: E402

APP = QApplication.instance() or QApplication([])


def combo(n):
    c = QComboBox()
    c.addItems([f"Font {i}" for i in range(n)])
    c.resize(200, 26)
    c.show()
    bigcombo.watch(c)
    return c


class BigComboTests(unittest.TestCase):
    def test_a_big_combo_opens_a_searchable_list(self):
        c = combo(300)
        got = []
        c.activated.connect(got.append)
        QTest.mouseClick(c, Qt.LeftButton)
        pop = c.popup
        self.assertEqual(pop.list.count(), 300)
        self.assertLess(pop.height(), 600)                                   # (a list that scrolls, not 300 rows)
        pop.search.setText("font 12")
        self.assertEqual([pop.list.item(i).text() for i in range(pop.list.count())][:2], ["Font 12", "Font 120"])
        QTest.keyClick(pop.search, Qt.Key_Down)
        pop.search.returnPressed.emit()
        self.assertEqual((got, c.currentText()), ([120], "Font 120"))

    def test_a_small_combo_keeps_qts_list(self):
        c = combo(10)
        QTest.mouseClick(c, Qt.LeftButton)
        self.assertFalse(hasattr(c, "popup"))
        c.hidePopup()

    def test_a_menu_search_lists_the_matches_and_picks(self):
        menu = QMenu()
        picked = []
        box = searchbox.install(menu, picked.append, "搜尋…")
        menu.addAction("x")
        for i in range(100):
            box.add("cat", f"Item {i}", f"builtin:item{i}")
        searchbox.finish(box)
        menu.show()
        box.search.setText("item 5")
        self.assertEqual(box.results.count(), 11)
        self.assertFalse(menu.actions()[2].isVisible())                      # (the categories are hidden while searching)
        box.search.returnPressed.emit()
        self.assertEqual(picked, ["builtin:item5"])
        box.search.setText("zzz")
        self.assertFalse(box.results.item(0).flags() & Qt.ItemIsEnabled)


class SteerTests(unittest.TestCase):
    def test_an_event_while_it_is_let_go_of(self):
        """Python's collector empties the search box's event filter before Qt has let go of it: an event then is nobody's, not an error."""
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QMenu
        from kiasecut.ui import searchbox
        menu = QMenu()
        box = searchbox.SearchBox(menu, lambda p: None)
        for kind in (QEvent.FocusOut, QEvent.Hide):
            steer = searchbox.Steer(box)
            vars(steer).clear()
            self.assertFalse(steer.eventFilter(menu, QEvent(kind)))
            steer = searchbox.Steer(box)
            kept = dict(vars(box))
            vars(box).clear()                                   # (the box itself first)
            self.assertFalse(steer.eventFilter(menu, QEvent(kind)))
            box.take_focus()                                    # (asked for before)
            vars(box).update(kept)


class NoItemsTests(unittest.TestCase):
    """What is chosen may open a dialog (選擇字型檔…), and the list is deleted while it is up: no item of it may be held in Python then
    (it would stand for its address for ever, and the program ended when something made there later was deleted)."""

    def items(self):
        gc.collect()
        return sum(isinstance(o, QListWidgetItem) for o in gc.get_objects())

    def test_none_is_held_while_a_choice_is_acted_on(self):
        for how in ("click", "enter"):
            for groups in (False, True):
                if groups and how == "enter":
                    continue
                with self.subTest(how=how, groups=groups):
                    win = QMainWindow()
                    combo = QComboBox(win)
                    combo.setGeometry(0, 0, 300, 26)
                    combo.addItems([f"item {i}" for i in range(40)])
                    if groups:
                        combo.setProperty("kcGroups", [("all", [f"item {i}" for i in range(40)])])
                    bigcombo.watch(combo)
                    win.resize(600, 900)
                    win.show()
                    QTest.qWait(20)
                    before, seen, picked = self.items(), [], []
                    combo.activated.connect(lambda i: (picked.append(i), seen.append(self.items())))
                    QTest.keyClick(combo, Qt.Key_F4)
                    lst = combo.popup.lists[0] if groups else combo.popup.list
                    QTest.qWait(20)
                    if how == "click":
                        QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(20, lst.sizeHintForRow(0) * 2 + 3))
                    else:
                        QTest.keyClick(combo.popup.search, Qt.Key_Down)
                        QTest.keyClick(combo.popup.search, Qt.Key_Down)
                        QTest.keyClick(combo.popup.search, Qt.Key_Return)
                    self.assertEqual((picked, seen), ([2], [before]))
                    win.close()


class DialogTests(unittest.TestCase):
    """A choice that opens a dialog: the list is asked for it in the middle of its own mouse or key event, and has to be there still when the
    dialog closes and the event goes on (選擇字型檔…: the program ended there every time)."""

    def setUp(self):
        self.win = QMainWindow()
        self.win.resize(700, 500)
        self.win.show()
        self.addCleanup(self.win.close)
        QTest.qWait(20)

    def running(self, do):
        """do() as the program runs: from its event loop. (Outside of any, Qt deletes what is to be deleted later in the first one there is.)"""
        loop, wrong = QEventLoop(), []

        def run():
            try:
                do()
            except BaseException as exc:
                wrong.append(exc)
            finally:
                loop.quit()
        QTimer.singleShot(0, run)
        loop.exec()
        if wrong:
            raise wrong[0]

    def dialog(self, *lists):
        """Shown until everything that closes has long done so; then, whether each of the lists is still there."""
        dlg = QDialog(self.win)
        QTimer.singleShot(3 * CLOSE_MS + 200, dlg.reject)
        dlg.exec()
        self.there.append([shiboken6.isValid(w) for w in lists])

    def test_from_a_combo_box(self):
        for groups in (False, True):
            for how in ("click",) if groups else ("click", "enter"):
                with self.subTest(groups=groups, how=how):
                    combo, self.there = QComboBox(self.win), []
                    names = [f"item {i}" for i in range(40 if not groups else 5)]
                    combo.addItems(names)
                    combo.setGeometry(0, 0, 300, 26)
                    if groups:
                        combo.setProperty("kcGroups", [("all", names)])
                    combo.show()
                    bigcombo.watch(combo)
                    QTest.keyClick(combo, Qt.Key_F4)
                    pop = combo.popup
                    lst = pop.lists[0] if groups else pop.list
                    combo.activated.connect(lambda _i: self.dialog(pop, lst))
                    QTest.qWait(400)
                    at = lst.visualItemRect(lst.item(1)).center()
                    self.running((lambda: QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, at)) if how == "click" else
                                 (lambda: QTest.keyClick(pop.search, Qt.Key_Return)))
                    self.assertEqual(self.there, [[True, True]])
                    QTest.qWait(CLOSE_MS + 400)
                    self.assertFalse(shiboken6.isValid(pop))         # (and then it does go)

    @unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
    def test_from_the_search_of_a_menu(self):
        winmenu.install()
        for how in ("click", "enter"):
            with self.subTest(how=how):
                self.there = []
                menu = winmenu.Menu(self.win)
                box = searchbox.SearchBox(menu, lambda _p: self.dialog(results, search, panel))
                for name in ("mix", "multiply"):
                    box.add("", name, name)
                box.groups.append(menu.addAction("category"))
                menu.popup(self.win.mapToGlobal(QPoint(200, 100)))
                QTest.qWait(50)
                results, search, panel = box.results, box.search, winmenu._session.panels[0]
                search.setText("m")
                QTest.qWait(50)
                del menu, box
                at = results.visualItemRect(results.item(1)).center()
                self.running((lambda: QTest.mouseClick(results.viewport(), Qt.LeftButton, Qt.NoModifier, at)) if how == "click" else
                             (lambda: QTest.keyClick(search, Qt.Key_Return)))
                self.assertEqual(self.there, [[True, True, True]])

    @unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
    def test_from_a_row_of_a_menu(self):
        winmenu.install()
        self.there = []
        menu = winmenu.Menu(self.win)
        menu.addAction("open...", lambda: self.dialog(panel))
        menu.popup(self.win.mapToGlobal(QPoint(200, 100)))
        QTest.qWait(300)
        panel = winmenu._session.panels[0]
        self.running(lambda: QTest.mouseClick(panel, Qt.LeftButton, Qt.NoModifier, QPoint(40, panel.rows[0].y + 8)))
        self.assertEqual(self.there, [[True]])
        QTest.qWait(CLOSE_MS + 400)
        self.assertFalse(shiboken6.isValid(panel))


class GroupTests(unittest.TestCase):
    def test_the_long_node_menus_have_groups_that_hold_every_choice_once(self):
        for ref, name in (("builtin:nodes/math", "op"), ("builtin:nodes/mix", "blend"), ("builtin:nodes/vector_math", "op")):
            q = next(p for p in fx.get(ref).params if p.name == name)
            groups = menugroups.of(q.items)
            self.assertIsNotNone(groups, ref)
            flat = [n for _t, g in groups for n in g]
            self.assertEqual(sorted(flat), sorted(q.items), ref)
        self.assertIsNone(menugroups.of(["a", "b"]))

    def test_a_clip_s_blend_modes_are_grouped_and_a_click_picks(self):
        c = QComboBox()
        names = ["正常", "正片疊底", "濾色", "疊加", "變暗", "變亮", "顏色減淡", "顏色加深", "強光", "柔光", "差值", "排除", "相加"]
        c.addItems(names)
        c.setProperty("kcGroups", menugroups.of(names))
        c.show()
        bigcombo.watch(c)
        got = []
        c.activated.connect(got.append)
        QTest.mouseClick(c, Qt.LeftButton)
        pop = c.popup
        self.assertIsInstance(pop, GroupMenu)
        lst = pop.lists[1]
        QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, lst.visualItemRect(lst.item(1)).center())
        self.assertEqual((c.currentText(), got), ("正片疊底", [c.currentIndex()]))


if __name__ == "__main__":
    unittest.main()
