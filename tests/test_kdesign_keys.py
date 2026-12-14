"""KiaseDesign's keys and KiaseCut's: KiaseDesign's commands have a place of their own in the one registry (a key of
KiaseCut's window is no clash there, and taking one never takes it from KiaseCut); its 快速鍵 page offers only its places;
Ctrl+D in its layer list is 再製 as everywhere in it (KiaseCut's list keeps 取消選取); R over its canvas is its 矩形 tool,
never KiaseCut's grab, but G and S grab as in KiaseCut; KiaseCut's keys for the same things work too where they mean
nothing else here (X deletes, Shift+D copies, Ctrl+Up moves up, H hides, Alt+L locks, F2 renames)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QLineEdit  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import shortcuts  # noqa: E402
from kiasecut.ui import shortcut_editor  # noqa: E402
from kiasecut.ui.layers import LayerList  # noqa: E402
from kiasedesign import document, prefs, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def key(k, mods=Qt.NoModifier, kind=QEvent.KeyPress):
    return QKeyEvent(kind, k, mods)


class KeyTests(unittest.TestCase):
    def setUp(self):
        prefs.register()
        shortcuts.set_changes({})
        self.addCleanup(shortcuts.set_changes, {})

    def window(self):
        w = DesignWindow(*document.demo())
        w.resize(1200, 800)
        w.show()
        shots.settle(2)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        return w

    def test_kiasedesign_s_commands_have_a_place_of_their_own(self):
        self.assertEqual({shortcuts.BY_ID[cid].scope for cid, _l, _k in prefs.COMMANDS}, {"design"})
        self.assertEqual(shortcuts.clashes("design.duplicate", "Ctrl+D"), [])          # (KiaseCut's 取消選取: not here)
        self.assertEqual(shortcuts.clashes("edit.deselect", "Ctrl+D"), [])
        self.assertEqual(shortcuts.clashes("design.tool.select", "V"), [])             # (preview.select: the canvas's own)
        self.assertEqual(shortcuts.clashes("design.copy", "Ctrl+X"), ["design.cut"])   # (its own: still a clash)

    def test_its_shortcut_page_offers_its_places(self):
        self.assertEqual([sc for sc, _n in shortcut_editor.offered_scopes()], ["design", "preview", "node"])

    def test_ctrl_d_in_its_layer_list_is_the_window_s(self):
        w = self.window()
        lst = w.layers.list
        self.assertIsNone(lst.deselect)
        e = key(Qt.Key_D, Qt.ControlModifier, QEvent.ShortcutOverride)
        self.assertFalse(lst._deselects(e))                                            # (left to the window: 再製)
        kiasecut_s = LayerList()
        self.addCleanup(kiasecut_s.deleteLater)
        self.assertTrue(kiasecut_s._deselects(e))                                      # (KiaseCut's: 取消選取, as before)
        shortcuts.set_changes({"edit.deselect": ("Ctrl+Shift+A",)})
        self.assertFalse(kiasecut_s._deselects(e))                                     # (and its key, the user's)

    def test_r_over_its_canvas_is_the_rectangle_tool_whatever_is_selected(self):
        w = self.window()
        pv = w.preview
        clip = next(c for t in w.session.level()["tracks"] for c in t["clips"] if c.get("asset"))
        w.session.select([clip["id"]])
        shots.settle(2)
        pv.underMouse = lambda: True                                                   # (the pointer over it)
        self.assertIsNotNone(pv.selected_box())
        self.assertIsNone(pv._view_key(key(Qt.Key_R)))                                 # (矩形: Lunacy's key first)
        for k in (Qt.Key_S, Qt.Key_G):                                                 # (KiaseCut's grab: no command here has them)
            self.assertIsNotNone(pv._view_key(key(k)), k)
        shortcuts.set_changes({"design.tool.rect": ("G",), "preview.grab_rotate": ("Shift+R",)})
        self.assertIsNone(pv._view_key(key(Qt.Key_G)))                                 # (a key the user gave a command here: that)
        self.assertIsNotNone(pv._view_key(key(Qt.Key_R, Qt.ShiftModifier)))
        self.assertIsNotNone(pv._view_key(key(Qt.Key_Right)))                          # (the arrows nudge)

    def test_kiasecut_s_keys_for_the_same_things(self):
        k = shortcuts.keys
        self.assertIn("X", k("design.delete"))
        self.assertTrue({"Shift+D", "Ctrl+Shift+C"} <= set(k("design.duplicate")))
        self.assertEqual(k("design.align.right"), ("Alt+D",))                         # (Lunacy's 靠右對齊 wins Alt+D)
        self.assertIn("Ctrl+Up", k("design.up"))
        self.assertIn("Ctrl+Down", k("design.down"))
        self.assertIn("H", k("design.hide"))
        self.assertIn("Alt+L", k("design.lock"))
        self.assertEqual(k("design.rename"), ("F2",))
        self.assertEqual(k("design.duplicate")[0], "Ctrl+D")                          # (Lunacy's where the two differ)
        self.assertEqual(k("design.tool.rect"), ("R",))
        for cid, _l, _k in prefs.COMMANDS:                                             # (no key twice among its own)
            for one in k(cid):
                self.assertEqual(shortcuts.clashes(cid, one), [], (cid, one))

    def test_the_keys_do_it(self):
        from PySide6.QtTest import QTest
        from kiasecut import edit
        w = self.window()
        w.activateWindow()
        s = w.session
        clip = next(c for t in s.level()["tracks"] for c in t["clips"] if c.get("asset"))
        cid = clip["id"]
        n = lambda: sum(len(t["clips"]) for t in s.level()["tracks"])            # noqa: E731
        s.select([cid])
        shots.settle(2)
        before = n()
        QTest.keyClick(w, Qt.Key_D, Qt.ShiftModifier)
        shots.settle(2)
        self.assertEqual(n(), before + 1)                                              # (Shift+D: a copy)
        s.select([cid])
        shots.settle(2)
        QTest.keyClick(w, Qt.Key_F2)
        shots.settle(2)
        ed = w.layers.list.findChild(QLineEdit, "layer_name")
        self.assertIsNotNone(ed)                                                       # (F2: its name typed in over its row)
        QTest.keyClick(ed, Qt.Key_Escape)
        shots.settle(2)
        s.select([cid])
        shots.settle(2)
        QTest.keyClick(w, Qt.Key_H)
        shots.settle(2)
        self.assertTrue(edit.find(s.level(), cid)[1].get("hidden") or
                        any(t.get("hidden") for t in s.level()["tracks"] if any(c["id"] == cid for c in t["clips"])))
        s.select([cid])
        QTest.keyClick(w, Qt.Key_X)
        shots.settle(2)
        self.assertEqual(n(), before)                                                  # (X: deleted)


if __name__ == "__main__":
    unittest.main()
