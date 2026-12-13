"""KiaseDesign's keys and KiaseCut's: KiaseDesign's commands have a place of their own in the one registry (a key of
KiaseCut's window is no clash there, and taking one never takes it from KiaseCut); its 快速鍵 page offers only its places;
Ctrl+D in its layer list is 再製 as everywhere in it (KiaseCut's list keeps 取消選取); R, S, G over its canvas are its tools,
never KiaseCut's grab."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402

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
        for k in (Qt.Key_R, Qt.Key_S, Qt.Key_G):
            self.assertIsNone(pv._view_key(key(k)), k)
        pv.grab_keys = True                                                            # (KiaseCut's: a grab)
        self.assertIsNotNone(pv._view_key(key(Qt.Key_G)))


if __name__ == "__main__":
    unittest.main()
