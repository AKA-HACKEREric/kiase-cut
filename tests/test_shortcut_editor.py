"""快速鍵 page of the settings (ui/shortcut_editor.py) and the sets (keysets.py)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest import mock  # noqa: E402

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import keysets, shortcuts  # noqa: E402
from kiasecut.ui import settings_dialog  # noqa: E402
from kiasecut.ui.settings_dialog import SettingsDialog  # noqa: E402
from kiasecut.ui.shortcut_editor import KeyCapture  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.ini = os.path.join(self.root, "s.ini")
        patch = mock.patch.object(settings_dialog, "_store", lambda: QSettings(self.ini, QSettings.IniFormat))
        patch.start()
        self.addCleanup(patch.stop)
        shortcuts.set_changes({})
        self.addCleanup(shortcuts.set_changes, {})
        self.dlgs = []

    def make(self):
        d = self.root
        dlg = SettingsDialog(None, d, d, d, 7, use_gpu=False, autosave_limit=12, autosave_dir=d, cache_mode="project",
                             root_dir=d, ui_scale=120, node_gl=False, preview_gl=True, preview_direct=False,
                             menu_anim=False, preview_proxy=False, ram_cache=True, ram_idle=False, ram_share=40,
                             language="en", new_size=(1080, 1920), new_fps=30, export_dir=d, snap_on=False)
        self.addCleanup(shiboken6.delete, dlg)
        ed = dlg.shortcut_editor
        ed._ask_name = lambda title, default: self.name
        ed._ask_reassign = lambda key, labels: self.reassign
        ed._confirm_delete = lambda name: True
        self.name, self.reassign = "Mine", True
        return dlg, ed

    def sets_dir(self):
        return keysets.folder_in(self.root)


class EditorTests(Base):
    def test_page_lists_every_command_by_group(self):
        dlg, ed = self.make()
        self.assertIn("shortcuts", dlg.keys)
        self.assertEqual(set(ed.items), {c.id for c in shortcuts.COMMANDS})
        self.assertEqual(ed.items["edit.split"].text(1), "Ctrl+B, S")
        self.assertEqual(ed.items["edit.split"].parent().text(0), "編輯" if True else "")

    def test_search_by_name_and_by_key(self):
        dlg, ed = self.make()
        ed.search.setText("Ctrl+B")
        self.assertFalse(ed.items["edit.split"].isHidden())
        self.assertTrue(ed.items["file.new"].isHidden())
        ed.search.setText("")
        self.assertFalse(ed.items["file.new"].isHidden())
        ed.search.setText("分割")
        self.assertFalse(ed.items["edit.split"].isHidden())
        self.assertTrue(ed.items["edit.copy"].isHidden())

    def test_first_change_of_the_built_in_set_asks_for_a_set(self):
        dlg, ed = self.make()
        self.name = None                                     # (cancelled)
        self.assertFalse(ed.assign("edit.split", "Ctrl+Alt+K"))
        self.assertEqual(ed.active, keysets.BUILTIN)
        self.assertEqual(ed.sets, {})
        self.name = "Mine"
        self.assertTrue(ed.assign("edit.split", "Ctrl+Alt+K"))
        self.assertEqual(ed.active, "user:Mine")
        self.assertEqual(ed.keys_of("edit.split"), ("Ctrl+B", "S", "Ctrl+Alt+K"))
        self.assertEqual(ed.items["edit.split"].text(2), "●")
        self.assertEqual(shortcuts.keys("edit.split"), ("Ctrl+B", "S"))     # (not before OK)

    def test_ok_writes_the_set_and_uses_it(self):
        dlg, ed = self.make()
        ed.assign("edit.split", "Ctrl+Alt+K")
        dlg._accept()
        self.assertEqual(shortcuts.keys("edit.split"), ("Ctrl+B", "S", "Ctrl+Alt+K"))
        with open(os.path.join(self.sets_dir(), "Mine.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["keys"], {"edit.split": ["Ctrl+B", "S", "Ctrl+Alt+K"]})
        self.assertEqual(QSettings(self.ini, QSettings.IniFormat).value("shortcut_set"), "user:Mine")
        self.assertEqual(keysets.load_active(self.sets_dir(), QSettings(self.ini, QSettings.IniFormat)), "user:Mine")

    def test_cancel_changes_nothing(self):
        dlg, ed = self.make()
        ed.assign("edit.split", "Ctrl+Alt+K")
        dlg.reject()
        self.assertEqual(shortcuts.keys("edit.split"), ("Ctrl+B", "S"))
        self.assertFalse(os.path.exists(self.sets_dir()))

    def test_a_key_in_use_is_asked_about(self):
        dlg, ed = self.make()
        self.reassign = False
        self.assertFalse(ed.assign("edit.copy", "Ctrl+B"))
        self.assertEqual(ed.active, keysets.BUILTIN)
        self.assertEqual(ed.keys_of("edit.split"), ("Ctrl+B", "S"))
        self.reassign = True
        self.assertTrue(ed.assign("edit.copy", "Ctrl+B"))
        self.assertEqual(ed.keys_of("edit.split"), ("S",))
        self.assertEqual(ed.keys_of("edit.copy"), ("Ctrl+C", "Ctrl+B"))
        self.assertEqual(shortcuts.clashes("edit.copy", "Ctrl+B", ed.full()), [])

    def test_own_key_again_is_not_a_clash(self):
        dlg, ed = self.make()
        asked = []
        ed._ask_reassign = lambda key, labels: asked.append(key)
        self.assertFalse(ed.assign("edit.split", "Ctrl+B"))
        self.assertEqual(asked, [])

    def test_remove_and_reset(self):
        dlg, ed = self.make()
        ed.select("edit.duplicate")
        ed.key_list.setCurrentRow(1)
        ed.remove_key()
        self.assertEqual(ed.keys_of("edit.duplicate"), ("Ctrl+Shift+C", "Alt+D"))
        self.assertTrue(ed.reset_btn.isEnabled())
        ed.reset_command()
        self.assertEqual(ed.keys_of("edit.duplicate"), shortcuts.BY_ID["edit.duplicate"].keys)
        self.assertEqual(ed.changes(), {})
        self.assertFalse(ed.reset_btn.isEnabled())

    def test_capture_button_takes_the_pressed_keys(self):
        cap = KeyCapture("x")
        got = []
        cap.captured.connect(got.append)
        cap.show()
        cap.start()
        QTest.keyClick(cap, Qt.Key_Shift)                    # (a modifier alone is not a key)
        self.assertEqual(got, [])
        QTest.keyClick(cap, Qt.Key_K, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(got, ["Ctrl+Alt+K"])
        self.assertFalse(cap.waiting)
        QTest.keyClick(cap, Qt.Key_K)                        # (not waiting: nothing)
        self.assertEqual(got, ["Ctrl+Alt+K"])
        cap.deleteLater()


class SetTests(Base):
    def test_save_duplicate_rename_delete(self):
        dlg, ed = self.make()
        ed.assign("edit.copy", "F9")
        self.name = "Copy of mine"
        ed.duplicate()
        self.assertEqual(ed.set_names(), ["Copy of mine", "Mine"])
        self.assertEqual(ed.keys_of("edit.copy"), ("Ctrl+C", "F9"))
        self.name = "Other"
        ed.rename()
        self.assertEqual(ed.set_names(), ["Mine", "Other"])
        self.assertEqual(ed.active, "user:Other")
        ed.delete()
        self.assertEqual(ed.set_names(), ["Mine"])
        self.assertEqual(ed.active, keysets.BUILTIN)
        self.assertEqual(ed.keys_of("edit.copy"), ("Ctrl+C",))

    def test_save_as_from_the_built_in_set_is_the_default_keys(self):
        dlg, ed = self.make()
        ed.save_as()
        self.assertEqual(ed.sets, {"Mine": {}})

    def test_deleted_sets_go_when_ok_is_pressed(self):
        dlg, ed = self.make()
        ed.assign("edit.copy", "F9")
        dlg._accept()
        self.assertTrue(os.path.exists(os.path.join(self.sets_dir(), "Mine.json")))
        dlg2, ed2 = self.make()
        self.assertEqual(ed2.active, "user:Mine")
        ed2.delete()
        self.assertTrue(os.path.exists(os.path.join(self.sets_dir(), "Mine.json")))      # (until OK)
        dlg2._accept()
        self.assertFalse(os.path.exists(os.path.join(self.sets_dir(), "Mine.json")))
        self.assertEqual(shortcuts.keys("edit.copy"), ("Ctrl+C",))

    def test_export_and_import(self):
        dlg, ed = self.make()
        ed.assign("edit.copy", "F9")
        path = os.path.join(self.root, "out.json")
        ed.export_file(path)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual((data["kiasecut_shortcuts"], data["name"], data["keys"]), (1, "Mine", {"edit.copy": ["Ctrl+C", "F9"]}))
        ed.use(keysets.BUILTIN)
        ed.import_file(path)
        self.assertEqual(ed.active, "user:Mine 2")                 # (the name is taken)
        self.assertEqual(ed.keys_of("edit.copy"), ("Ctrl+C", "F9"))

    def test_saving_keeps_the_keys_of_the_other_program(self):
        os.makedirs(self.sets_dir(), exist_ok=True)
        keysets.write(self.sets_dir(), "Mine", {"edit.copy": ["F9"], "design.tool.rect": ["F7"]})   # (KiaseDesign's too)
        QSettings(self.ini, QSettings.IniFormat).setValue(keysets.SETTING, "user:Mine")
        dlg, ed = self.make()
        self.assertNotIn("design.tool.rect", shortcuts.BY_ID)           # (KiaseCut does not know it)
        self.assertTrue(ed.assign("edit.copy", "F10"))
        ed.reset_command() if ed.current_id() else None
        ed.commit()
        changes, _notes = keysets.read(self.sets_dir(), "Mine")
        self.assertEqual(changes["design.tool.rect"], ["F7"])
        self.assertIn("F10", changes["edit.copy"])
        out = os.path.join(self.root, "out.json")
        ed.export_file(out)
        with open(out, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["keys"]["design.tool.rect"], ["F7"])

    def test_import_keeps_unknown_commands_aside_and_refuses_bad_keys(self):
        dlg, ed = self.make()
        good = os.path.join(self.root, "a.json")
        with open(good, "w", encoding="utf-8") as fh:
            json.dump({"kiasecut_shortcuts": 1, "name": "Foreign", "keys": {"edit.copy": ["F9"], "no.such": ["F1"]}}, fh)
        ed.import_file(good)
        self.assertEqual(ed.active, "user:Foreign")
        self.assertEqual(ed.keys_of("edit.copy"), ("F9",))
        self.assertIn("no.such", ed.status.text())
        self.assertEqual(ed.changes()["no.such"], ["F1"])               # (another program's: kept in the set, not used here)
        self.assertNotIn("no.such", shortcuts.BY_ID)
        for bad in ({"kiasecut_shortcuts": 1, "keys": {"edit.copy": ["Ctrl+Blah"]}},
                    {"kiasecut_shortcuts": 1, "keys": {"edit.copy": ["Ctrl+K, Ctrl+B"]}},
                    {"kiasecut_shortcuts": 1, "keys": {"edit.copy": "F9"}},
                    {"kiasecut_shortcuts": 2, "keys": {}}, {"other": 1}, [1]):
            with self.assertRaises(ValueError):
                keysets.parse(bad)
        before = dict(ed.sets)
        broken = os.path.join(self.root, "b.json")
        with open(broken, "w", encoding="utf-8") as fh:
            fh.write("{nope")
        with mock.patch("kiasecut.ui.shortcut_editor.QMessageBox.warning") as warn:
            ed.import_file(broken)
        self.assertTrue(warn.called)
        self.assertEqual(ed.sets, before)

    def test_names(self):
        self.assertEqual(keysets.clean_name(" a/b "), "a_b")
        with self.assertRaises(ValueError):
            keysets.clean_name("  ")
        with self.assertRaises(ValueError):
            keysets.clean_name("預設")

    def test_a_missing_set_falls_back_to_the_default(self):
        s = QSettings(self.ini, QSettings.IniFormat)
        s.setValue("shortcut_set", "user:Gone")
        self.assertEqual(keysets.load_active(self.sets_dir(), s), keysets.BUILTIN)
        self.assertEqual(shortcuts.changes(), {})


class WidgetKeys(Base):
    """The widgets' own keys are the registry's: rebound, the old key stops and the new one does it."""

    def test_node_view_takes_the_keys_of_its_commands(self):
        from kiasecut.ui.node_editor import GraphView
        self.assertTrue(GraphView.claims(Qt.Key_M, Qt.NoModifier))
        self.assertTrue(GraphView.claims(Qt.Key_Backspace, Qt.NoModifier))
        self.assertTrue(GraphView.claims(Qt.Key_Escape, Qt.NoModifier))
        shortcuts.set_changes({"node.mute": ("Ctrl+Alt+M",)})
        self.assertFalse(GraphView.claims(Qt.Key_M, Qt.NoModifier))
        self.assertTrue(GraphView.claims(Qt.Key_M, Qt.ControlModifier | Qt.AltModifier))

    def test_node_view_runs_the_command_of_the_key(self):
        from kiasecut.ui.node_editor import GraphView
        view = mock.MagicMock()
        view.carrying = False
        view.scene().focusItem.return_value = None
        press = lambda k, m=Qt.NoModifier: GraphView.keyPressEvent(view, QKeyEvent(QEvent.KeyPress, k, m))   # noqa: E731
        press(Qt.Key_M)
        self.assertEqual(view.editor.mute_selected.call_count, 1)
        shortcuts.set_changes({"node.mute": ("F9",)})
        with self.assertRaises(TypeError):                   # (no command: it goes on to the base class, which a mock is not)
            press(Qt.Key_M)
        self.assertEqual(view.editor.mute_selected.call_count, 1)
        press(Qt.Key_F9)
        self.assertEqual(view.editor.mute_selected.call_count, 2)
        press(Qt.Key_X)
        self.assertEqual(view.editor.remove_selected.call_count, 1)

    def test_timeline_grab_key(self):
        from kiasecut.ui.timeline import Timeline
        from test_edit import proj
        tl = Timeline()
        tl.resize(1200, 300)
        tl.set_project(proj())
        tl._grab_target = lambda: ("clip", 0)                # (the pointer is not over an offscreen widget)
        began = []
        tl._grab_begin = lambda *a: began.append(a)
        press = lambda k: tl._grab_filter(tl, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))   # noqa: E731
        shortcuts.set_changes({"timeline.grab": ("J",)})
        self.assertFalse(press(Qt.Key_G))
        self.assertEqual(began, [])
        self.assertTrue(press(Qt.Key_J))
        self.assertEqual(began, [("clip", 0)])


if __name__ == "__main__":
    unittest.main()


class KeyboardPictureTests(Base):
    def cell(self, kb, base, label=None):
        from kiasecut.ui.keyboard_view import CELLS
        return next(c for c in CELLS if c[1] == base and (label is None or c[0] == label))

    def test_keys_show_the_commands_of_the_layer(self):
        dlg, ed = self.make()
        kb = ed.keyboard
        self.assertEqual(kb.cell_commands(self.cell(kb, "Space")), ["play.toggle"])
        self.assertEqual(kb.cell_commands(self.cell(kb, "B")), [])
        kb.set_mods({"Ctrl"})
        self.assertEqual(kb.cell_commands(self.cell(kb, "B")), ["edit.split"])
        kb.set_held({"Shift"})
        self.assertEqual(kb.mods(), ("Ctrl", "Shift"))
        self.assertEqual(kb.cell_commands(self.cell(kb, "S")), ["file.save_as"])

    def test_picking_a_command_shows_its_layer_and_clicking_a_key_picks_it(self):
        dlg, ed = self.make()
        ed.select("edit.copy")                                  # (only Ctrl+C: the Ctrl layer; edit.split has a bare S, on the layer shown)
        self.assertEqual(ed.keyboard.mods(), ("Ctrl",))
        self.assertEqual(ed.current_id(), "edit.copy")
        ed.select("play.toggle")
        self.assertEqual(ed.keyboard.mods(), ())
        ed.keyboard.picked.emit("edit.copy")
        self.assertEqual(ed.current_id(), "edit.copy")

    def test_scope_picks_what_the_picture_and_list_show(self):
        dlg, ed = self.make()
        self.assertTrue(ed.items["node.grab"].isHidden())
        ed.set_scope("node")
        self.assertFalse(ed.items["node.grab"].isHidden())
        self.assertTrue(ed.items["edit.split"].isHidden())
        self.assertEqual(ed.keyboard.cell_commands(self.cell(ed.keyboard, "G")), ["node.grab"])
        ed.select("edit.split")                                 # (a command of another place: go there)
        self.assertEqual(ed.scope, "main")

    def test_drop_on_a_key_gives_it_and_a_drag_between_keys_moves_it(self):
        dlg, ed = self.make()
        ed._dropped("edit.split", "Ctrl+Alt+K", "")
        self.assertEqual(ed.keys_of("edit.split"), ("Ctrl+B", "S", "Ctrl+Alt+K"))
        ed._dropped("edit.split", "Ctrl+Alt+J", "Ctrl+Alt+K")
        self.assertEqual(ed.keys_of("edit.split"), ("Ctrl+B", "S", "Ctrl+Alt+J"))
        self.assertEqual(ed.keyboard.parse_drop(ed.tree.mimeData([ed.items["edit.split"]])), ("edit.split", ""))

    def test_undo_and_redo(self):
        dlg, ed = self.make()
        self.assertFalse(ed.undo_btn.isEnabled())
        ed.assign("edit.split", "Ctrl+Alt+K")
        self.assertEqual(ed.active, "user:Mine")
        self.assertTrue(ed.undo_btn.isEnabled())
        ed.assign("edit.copy", "Ctrl+Alt+J")
        ed.undo()
        self.assertEqual(ed.keys_of("edit.copy"), ("Ctrl+C",))
        self.assertEqual(ed.keys_of("edit.split"), ("Ctrl+B", "S", "Ctrl+Alt+K"))
        ed.undo()                                               # (back before the set was made)
        self.assertEqual(ed.active, keysets.BUILTIN)
        self.assertEqual(ed.sets, {})
        ed.redo()
        ed.redo()
        self.assertEqual(ed.keys_of("edit.copy"), ("Ctrl+C", "Ctrl+Alt+J"))
        self.assertFalse(ed.redo_btn.isEnabled())

    def test_held_modifiers_come_from_the_real_keyboard(self):
        dlg, ed = self.make()
        ed.isVisible = lambda: True                             # (its page is not the one on show)
        ev = QKeyEvent(QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier)
        ed.eventFilter(None, ev)
        self.assertEqual(ed.keyboard.mods(), ("Ctrl",))
        ed.eventFilter(None, QKeyEvent(QEvent.KeyRelease, Qt.Key_Control, Qt.NoModifier))
        self.assertEqual(ed.keyboard.mods(), ())


class SashTests(Base):
    def test_a_sash_between_the_picture_and_the_list(self):
        dlg, ed = self.make()
        self.assertEqual([ed.split.widget(0), ed.split.orientation()], [ed.keyboard, Qt.Vertical])
        self.assertFalse(ed.split.isCollapsible(0))


class PresetTests(Base):
    """Other editors' keys (keypresets.py): built-in sets that are used as they are and copied into a set of one's own when changed."""
    def test_every_preset_is_valid_and_has_no_clashes(self):
        from kiasecut import keypresets
        self.assertEqual({pid for pid, _t, _c in keypresets.PRESETS},
                         {"premiere", "kdenlive", "shotcut", "resolve", "capcut", "finalcut"})
        for pid, _title, changes in keypresets.PRESETS:
            with self.subTest(pid):
                parsed, notes = keysets.parse({"kiasecut_shortcuts": 1, "keys": changes})
                self.assertEqual(notes, [])
                for cid, ks in changes.items():                         # (written as Qt writes them, and not the default already)
                    self.assertEqual([shortcuts.norm(k) for k in ks], ks, cid)
                    self.assertIn(cid, parsed, cid)
                full = {c.id: tuple(parsed.get(c.id, c.keys)) for c in shortcuts.COMMANDS}
                for cid, ks in full.items():
                    for k in ks:
                        self.assertEqual(shortcuts.clashes(cid, k, full), [], (pid, cid, k))

    def test_choosing_a_preset_uses_its_keys(self):
        dlg, ed = self.make()
        ed.use(keysets.preset_key("premiere"))
        self.assertEqual(ed.keys_of("edit.split"), ("Ctrl+K",))
        dlg.shortcut_editor.commit()
        self.assertEqual(shortcuts.keys("edit.split"), ("Ctrl+K",))
        self.assertEqual(QSettings(self.ini, QSettings.IniFormat).value(keysets.SETTING), "preset:premiere")
        self.assertEqual(keysets.load_active(self.sets_dir(), QSettings(self.ini, QSettings.IniFormat)), "preset:premiere")
        self.assertEqual(shortcuts.keys("play.snap"), ("S",))
        self.assertEqual(os.listdir(self.root), ["s.ini"])                # (nothing written for it)

    def test_changing_a_preset_makes_a_set_of_ones_own_with_its_keys(self):
        dlg, ed = self.make()
        ed.use(keysets.preset_key("shotcut"))
        self.name = "My Shotcut"
        ed.select("edit.split")
        self.assertTrue(ed.assign("edit.split", "Ctrl+B"))
        self.assertEqual(ed.active, keysets.user_key("My Shotcut"))
        self.assertEqual(ed.keys_of("edit.split"), ("S", "Ctrl+B"))
        self.assertEqual(ed.keys_of("play.snap"), ("Ctrl+P",))            # (the rest of Shotcut's keys came along)
        self.assertEqual(keysets.preset_changes(keysets.preset_key("shotcut"))["edit.split"], ["S"])   # (the preset is as it was)

    def test_preset_names_are_not_free_for_a_set_of_ones_own(self):
        with self.assertRaises(ValueError):
            keysets.clean_name("Premiere Pro")
