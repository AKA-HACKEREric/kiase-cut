"""The keys written beside the items of the right-click menus (shortcuts.hint): the registry's, in step with what the user
sets, only on items that do what the key does, and never a second taker of the key."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QAction, QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu  # noqa: E402

from kiasecut import edit, shortcuts  # noqa: E402
from kiasecut.ui import main_window, timeline  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasecut.ui.winmenu import shortcut_text  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def shown(menu):
    """{item: the key beside it}."""
    return {a.text(): shortcut_text(a) for a in menu.actions() if a.text()}


class HintTests(unittest.TestCase):
    def tearDown(self):
        shortcuts.set_changes({})

    def test_shown_but_never_fires(self):
        win, got = QMainWindow(), []
        self.addCleanup(win.deleteLater)
        real = QAction("real", win)
        real.setShortcut("Ctrl+B")
        real.triggered.connect(lambda: got.append("real"))
        win.addAction(real)
        menu = QMenu(win)
        a = shortcuts.hint(menu.addAction("x", lambda: got.append("hint")), "edit.split")
        self.assertEqual(shortcut_text(a), "Ctrl+B")
        win.show()
        QTest.qWait(100)
        QTest.keyClick(win, Qt.Key_B, Qt.ControlModifier)
        self.assertEqual(got, ["real"])                      # (not ambiguous, and not the menu's)

    def test_plain_keys_none_and_a_command_without_one(self):
        menu = QMenu()
        text = lambda cid: shortcut_text(shortcuts.hint(menu.addAction("x"), cid))       # noqa: E731
        self.assertEqual(text("Tab"), QKeySequence("Tab").toString(QKeySequence.NativeText))
        self.assertEqual((text(None), text("edit.mask_by_shape")), ("", ""))
        shortcuts.set_changes({"edit.split": ("Ctrl+Alt+B",), "edit.copy": ()})
        self.assertEqual((text("edit.split"), text("edit.copy")), ("Ctrl+Alt+B", ""))


class TimelineMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()
        cls.win.relink = lambda pr: True
        cls.win.set_project(proj())
        APP.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()

    def tearDown(self):
        shortcuts.set_changes({})

    def asked(self, module, open_it):
        menus = []

        class Quiet(QMenu):
            def exec(self, *_a):
                menus.append(self)
        with mock.patch.object(module, "Menu", Quiet):
            open_it()
        return shown(menus[-1])

    def at(self, x, cid="c1"):
        tl = self.win.timeline
        row = next(i for i, t in enumerate(tl.rows) if any(c["id"] == cid for c in t["clips"]))
        return self.asked(timeline, lambda: tl._menu(QPoint(int(x), int(tl.tops[row] + 8)), QPoint(5, 5)))

    def test_clip(self):
        got = self.at(self.win.timeline._x(0.5))
        self.assertEqual({k: got[k] for k in ("複製", "剪下", "貼上到播放頭", "在播放頭分割", "建立群組", "建立複合片段", "重新命名…")},
                         {"複製": "Ctrl+C", "剪下": "Ctrl+X", "貼上到播放頭": "Ctrl+V", "在播放頭分割": "Ctrl+B", "建立群組": "Ctrl+G",
                          "建立複合片段": "Alt+G", "重新命名…": "F2"})
        self.assertEqual((got["建立靜態片段"], got["建立元件"], got["顏色…"]), ("", "", ""))     # (no key does these)

    def test_a_compound_is_expanded_from_its_menu_and_by_its_key(self):
        win = self.win
        self.addCleanup(win.set_project, proj())
        c = win.apply_root("x", lambda root: edit.make_compound(root, root, ["c1", "c2"]))
        c["blend"] = "multiply"
        win.rebuild()
        got = self.at(win.timeline._x(0.5), c["id"])
        self.assertEqual((got["展開到時間線"], got["編輯複合片段"]), ("Alt+Shift+G", "Tab"))
        self.assertNotIn("展開到時間線", self.at(win.timeline._x(2.5), "c3"))        # (a sound)
        self.assertIn("展開複合片段到時間線", [a.text().partition("(")[0] for a in win.findChildren(QAction)])
        win.timeline.clipAction.emit("expand", c["id"])
        self.assertEqual([k["id"] for t in win.proj["tracks"] for k in t["clips"] if k["type"] != "audio"], ["c1", "c2"])
        self.assertEqual(win.timeline.selected_ids, {"c1", "c2"})
        self.assertIn("混合模式", win.statusBar().currentMessage())
        win.do_undo()
        self.assertEqual([k["type"] for t in win.proj["tracks"] for k in t["clips"] if k["type"] != "audio"], ["compound"])
        win.timeline.set_selection({c["id"]}, c["id"])
        win.expand_compound()                                    # (what the key and the 編輯 menu do)
        self.assertEqual(len([k for t in win.proj["tracks"] for k in t["clips"] if k["type"] == "image"]), 2)

    def test_follows_the_users_keys(self):
        shortcuts.set_changes({"edit.compound": ("Ctrl+Alt+M",)})
        self.assertEqual(self.at(self.win.timeline._x(0.5))["建立複合片段"], "Ctrl+Alt+M")

    def test_track(self):
        got = self.at(10)
        self.assertEqual((got["鎖定軌道"], got["隱藏軌道"]), ("Alt+L", "H"))
        self.assertEqual(got["重新命名軌道…"], "F2")
        self.assertEqual(got["設為參考軌道（只在剪輯時看到 / 聽到）"], "R")
        got = self.at(10, "c3")                              # (a sound track)
        self.assertEqual((got["靜音軌道"], got["獨奏軌道"]), ("M", ""))

    def test_marker_only_while_the_key_adds_one(self):
        tl = self.win.timeline
        tl.selected_tracks = set()
        ask = lambda: self.asked(timeline, lambda: tl._marker_menu(None, QPoint(5, 5)))["在播放頭新增標記"]     # noqa: E731
        self.assertEqual(ask(), "M")
        tl.select_tracks({tl.rows[0]["id"]})                 # (M mutes them now)
        self.assertEqual(ask(), "")

    def test_preview(self):
        got = self.asked(main_window, lambda: self.win.preview_menu(QPoint(5, 5), "c1"))
        self.assertEqual((got["水平翻轉"], got["垂直翻轉"], got["鋼筆工具"], got["標尺"]), ("Shift+H", "Shift+V", "P", "Ctrl+R"))

    def test_every_table_names_commands(self):
        from kiasecut.ui.layers import LayerPanel
        for cid in [*timeline.CLIP_KEYS.values(), *timeline.SWITCH_KEYS.values(), *LayerPanel.menu_keys.values()]:
            self.assertIn(cid, shortcuts.BY_ID)


if __name__ == "__main__":
    unittest.main()
