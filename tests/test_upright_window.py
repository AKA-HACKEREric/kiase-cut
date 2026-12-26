"""Old photos and videos that are stored turned, in the windows (ui/uprights.py, kiasedesign/uprights.py): what the status bar says when
a project is opened, 沒轉正的片段, 照原檔方向修正 and its undo, a file that is found again, clips from elsewhere, KiaseDesign's files."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import edit, library, project, relink, upright, userlib  # noqa: E402
from kiasecut.ui import uprights, window_project  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = files.APP
S = 1_000_000
HOME = tempfile.mkdtemp()
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
MainWindow.show_project_manager = lambda self, *a, **k: None
OLD, UP = (files.UP[1], files.UP[0]), files.UP


def settle(seconds=0.3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp().replace("\\", "/")
        cls.photo, cls.plain = files.photo(cls.tmp, 6), files.photo(cls.tmp, 1)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def old_project(self, name, *changes, path=None):
        """A project of an old program: a clip of the photo for each of changes, one after another; the path of its file."""
        p = project.new(files.W, files.H, 10)
        for i, change in enumerate(changes):
            c = library.place_item(p, {"kind": "image", "name": f"photo {i}", "path": path or self.photo, "width": OLD[0], "height": OLD[1], "turn": 0}, None, 0)
            c.update(start_us=i * 2 * S, duration_us=2 * S)
            change(p, c)
        project.refresh_duration(p)
        project.link(p)
        library.add_from_project(p)
        return files.old_file(p, self.tmp, name)


nothing = lambda p, c: None
turned = lambda p, c: c["transform"].update(rotation=90.0)


class Window(Case):
    def setUp(self):
        self.win = MainWindow()
        self.win.show()
        self.win.statusBar().clearMessage()

    def tearDown(self):
        self.win.dirty = False
        self.win.close()
        settle(0.05)

    def said(self):
        return self.win.statusBar().currentMessage()

    def test_opening(self):
        win = self.win
        self.assertTrue(win.open_path(self.old_project("a", nothing, turned, turned)))
        self.assertEqual(self.said(), "1 個直拍片段已轉正，2 個調過的維持原樣（編輯 → 沒轉正的片段）")
        self.assertTrue(win.dirty)
        self.assertEqual((library.lib(win.proj)["items"][0]["width"], library.lib(win.proj)["items"][0]["height"]), UP)
        self.assertTrue(win.save_project())
        self.assertFalse(win.dirty)
        win.statusBar().clearMessage()
        self.assertTrue(win.open_path(win.path))
        self.assertEqual(self.said(), "", "said once")
        self.assertFalse(win.dirty)
        self.assertEqual(len(upright.kept(win.proj)), 2, "... and they can still be found")

    def test_a_project_without_any(self):
        path = self.old_project("b", turned, path=self.plain)
        data = json.load(open(path, encoding="utf-8"))
        for c in data["compounds"]["tl1"]["tracks"][-1]["clips"]:
            c["media"].update(width=UP[0], height=UP[1])
        json.dump(data, open(path, "w", encoding="utf-8"))
        self.assertTrue(self.win.open_path(path))
        self.assertEqual((self.said(), self.win.dirty), ("", False))

    def test_the_list_and_the_fix(self):
        win = self.win
        in_compound = lambda p, c: (turned(p, c), edit.make_compound(p, p, [c["id"]]))

        def in_group(p, c):
            k = files.other(p)
            k.update(start_us=c["start_us"])
            edit.make_group(p, p, [c["id"], k["id"]])
        win.open_path(self.old_project("c", turned, in_compound, in_group))
        kept = upright.kept(win.proj)
        self.assertEqual(len(kept), 3)
        win.uprights.show_kept()
        dlg = win.uprights.dialog
        rows = {dlg.list.topLevelItem(i).data(0, Qt.UserRole)[1]: dlg.list.topLevelItem(i) for i in range(dlg.list.topLevelItemCount())}
        self.assertEqual(set(rows), {c["id"] for _k, c in kept})
        for cid, row in rows.items():
            dlg.list.itemDoubleClicked.emit(row, 0)
            settle(0.05)
            self.assertEqual(win.timeline.selected_ids, {cid}, "shown and picked, wherever it is")
        one = next(iter(rows))
        dlg.list.clearSelection()
        rows[one].setSelected(True)
        dlg.one.click()
        self.assertEqual(dlg.list.topLevelItemCount(), 2)
        self.assertNotIn(one, {c["id"] for _k, c in upright.kept(win.proj)})
        dlg.every.click()
        self.assertEqual((dlg.list.topLevelItemCount(), upright.kept(win.proj)), (0, []))
        win.do_undo()
        self.assertEqual(dlg.list.topLevelItemCount(), 2)
        win.do_undo()
        self.assertEqual({c["id"] for _k, c in upright.kept(win.proj)}, set(rows))
        dlg.close()

    def test_a_clips_menu(self):
        win = self.win
        win.open_path(self.old_project("d", turned))
        ((_kid, c),) = upright.kept(win.proj)
        win.timeline.set_selection({c["id"]}, c["id"])
        win.on_clip_action("upright", c["id"])
        self.assertEqual(upright.kept(win.proj), [])
        c = edit.find(win.proj, c["id"])[1]
        self.assertEqual((c["media"]["width"], c["media"]["height"], c["transform"]["rotation"]), (*UP, 0.0))

    def test_a_file_that_comes_back(self):
        """Looked at then by the same rules, said in the status bar - and one undo step."""
        win = self.win
        later = f"{self.tmp}/later.jpg"
        shutil.copy(self.photo, later)
        path = self.old_project("e", nothing, turned, path=later)
        os.remove(later)
        win.relink = lambda proj: True
        self.assertTrue(win.open_path(path))
        self.assertEqual((self.said(), win.dirty), ("", False))
        before = json.loads(project.dumps(win.proj))["compounds"]
        shutil.copy(self.photo, later)
        win.recheck_missing()
        self.assertEqual(self.said(), "1 個直拍片段已轉正，1 個調過的維持原樣（編輯 → 沒轉正的片段）")
        self.assertEqual(len(upright.kept(win.proj)), 1)
        win.do_undo()
        self.assertEqual(json.loads(project.dumps(win.proj))["compounds"], before)

    def test_brought_back_from_an_autosave(self):
        """After a program of before had crashed: said as when a project is opened, and the project's own file is kept as it was."""
        project_file = self.old_project("rec", nothing)
        autosaves = os.path.join(self.tmp, "autosaves")
        os.makedirs(autosaves)
        save = os.path.join(autosaves, "rec.kiasecut.json")
        shutil.copy(self.old_project("rec-later", nothing, turned), save)
        with open(project_file, "rb") as fh:
            before = fh.read()

        class Box(QMessageBox):
            def exec(box):
                return 0

            def clickedButton(box):
                return box.buttons()[0]
        self.win.autosave_dir = autosaves
        for name, new in (("QMessageBox", Box),):
            p = mock.patch.object(window_project, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(window_project.recovery, "crashed", lambda where: [("session", {"autosave": save, "project": project_file})]).start()
        mock.patch.object(window_project.recovery, "forget", lambda session: None).start()
        self.assertTrue(self.win.offer_recovery())
        self.assertIn("已從自動存檔回復", self.said())
        self.assertIn("1 個直拍片段已轉正，1 個調過的維持原樣", self.said())
        self.assertTrue(self.win.dirty)
        kept = os.path.join(os.path.dirname(project_file), "Backup", "rec.v21.kiasecut.json")
        with open(kept, "rb") as fh:
            self.assertEqual(fh.read(), before, "the project as the program of before had left it")
        with open(project_file, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.win.dirty = False                               # ... and one that is opened by hand, a project with no file yet
        self.assertTrue(self.win.open_path(save))
        self.assertEqual(self.said(), "1 個直拍片段已轉正，1 個調過的維持原樣（編輯 → 沒轉正的片段）")

    def test_an_autosave_whose_project_cannot_be_kept(self):
        """Nothing is put upright then, as when the project itself is opened."""
        project_file, save = self.old_project("rec2", nothing), self.old_project("rec2-later", nothing)
        with mock.patch.object(project, "original_copy", lambda path, version: None):
            p = project.load(save, stands_for=project_file)
        self.assertEqual((project.turned.up, project.turned.no_copy), ([], True))
        self.assertIsNone(next(project.all_clips(p))["media"]["turn"])

    def test_relinked_to_another_file(self):
        """One that stands in for it: a clip that keeps its look keeps it, another is upright."""
        stand_in = f"{self.tmp}/stand-in.jpg"
        shutil.copy(files.photo(self.tmp, 8), stand_in)
        self.win.open_path(self.old_project("f", nothing, turned))
        p = self.win.proj
        relink.apply(p, {self.photo: stand_in}, {stand_in: library.probe(stand_in)})
        a, b = sorted((c for t in p["tracks"] for c in t["clips"]), key=lambda c: c["start_us"])
        self.assertEqual([(c["media"]["width"], c["media"]["height"], bool(c["media"].get("as_stored"))) for c in (a, b)], [(*UP, False), (*OLD, True)])

    def test_copied_from_another_project(self):
        """The clips say themselves what was decided about them."""
        win = self.win
        win.open_path(self.old_project("g", nothing, turned))
        clips = [c["id"] for t in win.proj["tracks"] for c in t["clips"]]
        copied = edit.copy_clips(win.proj, clips, win.proj)
        q = project.link(project.new(files.W, files.H, 10))
        made = edit.paste_clips(q, q, copied, 0)
        self.assertEqual(sorted(bool(c["media"].get("as_stored")) for c in made), [False, True])
        self.assertIsNone(upright.last)
        for item in copied["items"]:                         # (copied by a program that knew nothing of it)
            for k in ("turn", "as_stored"):
                item["clip"]["media"].pop(k, None)
            item["clip"]["media"].update(width=OLD[0], height=OLD[1])
        q = project.link(project.new(files.W, files.H, 10))
        made = edit.paste_clips(q, q, copied, 0)
        self.assertEqual(sorted(bool(c["media"].get("as_stored")) for c in made), [False, True])
        self.assertEqual((len(upright.last.up), len(upright.last.kept)), (1, 1))
        upright.last = None

    def test_a_compound_of_the_library(self):
        def in_compound(p, c):
            self.kid = edit.make_compound(p, p, [c["id"]])["compound_id"]
        p = project.load(self.old_project("h", in_compound), keep_original=False, put_upright=False)
        folder = os.path.join(project.LIBRARY_ROOT, "packs")
        os.makedirs(folder, exist_ok=True)
        path = userlib.save_compound(project.LIBRARY_ROOT, folder, "pack", p, self.kid)
        data = json.load(open(path, encoding="utf-8"))
        data["version"] = 21
        for comp in data["compounds"].values():
            for t in comp["tracks"]:
                for c in t["clips"]:
                    for k in ("turn", "as_stored"):
                        (c.get("media") or {}).pop(k, None)
        json.dump(data, open(path, "w", encoding="utf-8"))
        self.win.open_path(self.old_project("i", nothing, path=self.plain))
        self.win.place_library_compound(path, "", 0)
        self.assertEqual(self.said(), "1 個直拍片段已轉正")
        self.assertEqual(upright.kept(self.win.proj), [])

    def test_components(self):
        """The photo of a component, and one that a clip of it was given: both stay as they were."""
        def component(p, c):
            c["transform"]["scale"] = 0.9
            k = edit.make_compound(p, p, [c["id"]], static=True, component=True)
            comp = k["compound"]
            pid = "p1"
            comp["params"] = [{"id": pid, "name": "photo", "kind": "image", "default": self.photo, "binds": [[c["id"], "source"]]}]
            k["params"] = {pid: self.photo}
        self.win.open_path(self.old_project("j", component))
        self.assertEqual(self.said(), "2 個調過的維持原樣（編輯 → 沒轉正的片段）")


class Design(Case):
    def test_a_kdesign_file(self):
        from kiasedesign import document, kdesign
        from kiasedesign.window import DesignWindow
        root, kid = document.new((files.W, files.H))
        lvl = root["compounds"][kid]
        edit.ROOTS.append(root)
        try:
            c = library.place_item(lvl, {"kind": "image", "name": "photo", "path": self.photo, "width": OLD[0], "height": OLD[1], "turn": 0}, None, 0)
            edit.flatten_static(lvl, root["fps"])
        finally:
            edit.ROOTS.pop()
        path = f"{self.tmp}/old.kdesign"
        kdesign.write(path, root, preview=False)
        self.age(path)
        win = DesignWindow()
        try:
            doc = win.open_file(path)
            ((_k, k),) = upright.kept(doc.session.root)
            self.assertEqual(k["id"], c["id"], "never adjusted, and left as it was all the same: the file has no copy")
            win.session.select([k["id"]], k["id"])
            from kiasedesign import uprights as design
            design.pick(win)
            design.fix(win)
            self.assertEqual(upright.kept(doc.session.root), [])
            win.undo()
            self.assertEqual(len(upright.kept(doc.session.root)), 1)
        finally:
            for d in win.docs:
                d.path = d.path
            win.close_all = True
            win.hide()
            win.deleteLater()

    def age(self, path):
        """The file as an older program wrote it."""
        import zipfile
        with zipfile.ZipFile(path) as z:
            held = {n: z.read(n) for n in z.namelist()}
        doc = json.loads(held["document.json"])

        def strip(v):
            for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()):
                strip(x)
            if isinstance(v, dict):
                v.pop("turn", None)
                v.pop("as_stored", None)
        strip(doc)
        doc["project"].update(version=21, min_reader=11)
        held["document.json"] = json.dumps(doc).encode()
        with zipfile.ZipFile(path, "w") as z:
            for n, b in held.items():
                z.writestr(n, b)


if __name__ == "__main__":
    unittest.main()
