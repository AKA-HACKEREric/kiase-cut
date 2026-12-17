"""轉場 in the Library (userlib.save_transition, 我的 Library) and built-ins kept as files (transitions.FILE_DIR: KILO's own,
named "[KILO] …"): saved from a project, listed, put onto a junction in another project, and a file built-in made afresh
with new ids."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import edit, library, project, transitions, userlib  # noqa: E402
from test_transitions_model import KEY, S, proj, tx  # noqa: E402


class Saved(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        userlib.ensure_layout(self.root)

    def made(self):
        p = proj()
        h = edit.History(p)
        kid = h.do("新增轉場", edit.new_transition)
        transitions.slots(p["compounds"][kid])["b"]["transform"]["opacity"] = 0.5
        return p, kid

    def test_saved_listed_and_used_in_another_project(self):
        p, kid = self.made()
        path = userlib.save_transition(self.root, "我的擦除", p, kid)
        self.assertEqual(userlib.transition_files(self.root), [library.norm(path)])
        pack = userlib.load_compound(path)
        self.assertEqual(pack["name"], "我的擦除")
        q = proj()
        h = edit.History(q)
        h.do("轉場", lambda lvl: edit.add_transition(lvl, "c2", edit.add_library_compound(edit._root(lvl), pack)))
        x = tx(q, "c2")
        comp = q["compounds"][x["id"]]
        self.assertTrue(transitions.is_transition(comp))
        self.assertEqual(comp["name"], "我的擦除")
        self.assertEqual(transitions.slots(comp)["b"]["transform"]["opacity"], 0.5)
        h.do("轉場", lambda lvl: edit.add_transition(lvl, "c3", edit.add_library_compound(edit._root(lvl), pack)))
        self.assertEqual(tx(q, "c3")["id"], x["id"])                        # (the same file: one compound in the project)

    def test_only_a_transition_is_saved_as_one(self):
        p, _kid = self.made()
        with self.assertRaises(ValueError):
            userlib.save_transition(self.root, "x", p, p["active_timeline"])


class Page(unittest.TestCase):
    def test_my_library_page_lists_them_and_drags_their_file(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from kiasecut.ui.timeline import TRANSITION_MIME
        from kiasecut.ui.transition_library import LibraryTransitions
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        userlib.ensure_layout(root)
        p = proj()
        kid = edit.History(p).do("新增轉場", edit.new_transition)
        page = LibraryTransitions()
        page.set_root(root)
        self.assertEqual(page.list.count(), 0)
        path = userlib.save_transition(root, "閃一下", p, kid)
        page.refresh()
        self.assertEqual(page.list.count(), 1)
        it = page.list.item(0)
        self.assertEqual(it.text(), "閃一下")
        self.assertFalse(it.icon().isNull())
        self.assertEqual(bytes(page.list.mimeData([it]).data(TRANSITION_MIME)).decode(), "lib:" + library.norm(path))


class FileBuiltIns(unittest.TestCase):
    def test_a_file_in_the_folder_is_a_built_in_made_afresh(self):
        p = proj()
        h = edit.History(p)
        kid = h.do("新增轉場", edit.new_transition)
        comp = p["compounds"][kid]
        transitions.slots(comp)["a"]["transform"]["opacity"] = 0.25
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        pack = {"format": "kiasecut-compound", "version": project.VERSION, "root": kid, "name": "[KILO] 測試",
                "compounds": {kid: json.loads(json.dumps(comp))}}
        with open(os.path.join(folder, "kilo_test.kccomp"), "w", encoding="utf-8") as fh:
            json.dump(pack, fh)
        with mock.patch.object(transitions, "FILE_DIR", folder):
            found = transitions._file_builtins()
        self.assertEqual(list(found), ["kilo_test"])
        with mock.patch.dict(transitions.BUILTINS, found):
            a = transitions.builtin("kilo_test", edit.new_clip_id)
            b = transitions.builtin("kilo_test", edit.new_clip_id)
            self.assertEqual((a["name"], a["builtin"], a["kind"]), ("[KILO] 測試", "kilo_test", "transition"))
            self.assertEqual(transitions.slots(a)["a"]["transform"]["opacity"], 0.25)
            self.assertFalse({c["id"] for t in a["tracks"] for c in t["clips"]} & {c["id"] for t in b["tracks"] for c in t["clips"]})
            q = proj()
            edit.History(q).do("轉場", edit.add_transition, "c2", "builtin:kilo_test")
            self.assertEqual(tx(q, "c2")["id"], "tx_kilo_test")

    def test_shipped_ones_load(self):
        for key in transitions._file_builtins():
            comp = transitions.builtin(key, edit.new_clip_id)
            self.assertTrue(transitions.is_transition(comp), key)
            self.assertEqual(sorted(transitions.slots(comp)), ["a", "b"], key)


if __name__ == "__main__":
    unittest.main()
