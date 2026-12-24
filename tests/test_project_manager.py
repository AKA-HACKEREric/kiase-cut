"""The project manager: every project (the projects folder and the recent list) with its
thumbnail; thumbnails from a saved frame or a static compound named _thumbnail."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kiasecut import edit, project, thumbnail, workspace  # noqa: E402
from kiasecut.ui.project_manager import Crumb, ProjectManager, label  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())      # (the manager remembers its folder: not in the real settings)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.home = os.path.join(self.dir, "KiaseCut")
        os.makedirs(self.home)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, name, where=None):
        return workspace.create(where or self.home, name)


class FindTests(Base):
    def test_folder_and_recent(self):
        _, a = self.make("A")
        time.sleep(0.02)
        _, b = self.make("B")
        _, far = self.make("Far", self.dir)                       # outside the folder: only from recent
        os.makedirs(os.path.join(self.home, "not a project"))
        found = workspace.find_projects(self.home, [far, a, os.path.join(self.dir, "gone.kiasecut.json")])
        names = [workspace.project_name(p) for p in found]
        self.assertEqual(sorted(names), ["A", "B", "Far"])        # each once, missing ones left out
        self.assertEqual(names.index("B") < names.index("A"), True)      # newest first
        self.assertEqual(workspace.find_projects(os.path.join(self.dir, "nowhere")), [])


class FileManagerTests(Base):
    def names(self, pm):
        return [pm.list.item(i).text().split("\n")[0] for i in range(pm.list.count())]

    def test_only_what_is_in_the_folder_shows_and_the_recent_ones_have_their_own_node(self):
        _, a = self.make("A")
        sub = workspace.new_folder(self.home, "Sub")
        _, inside = self.make("Inside", sub)
        _, far = self.make("Far", self.dir)                       # lives elsewhere
        pm = ProjectManager(None, self.home, [far, a])
        self.assertEqual(self.names(pm), ["Sub", "A"])           # (Far is not in this folder: it is not listed here)
        top = [pm.tree.topLevelItem(i).text(0) for i in range(pm.tree.topLevelItemCount())]
        self.assertEqual(top, ["最近的專案", "KiaseCut"])
        pm._tree_clicked(pm.tree.topLevelItem(0), 0)
        self.assertEqual(sorted(self.names(pm)), ["A", "Far"])
        pm._tree_clicked(pm.tree.topLevelItem(1).child(0), 0)    # Sub, from the tree
        self.assertEqual(self.names(pm), ["Inside"])
        self.assertEqual(pm.tree.currentItem().text(0), "Sub")
        crumbs = [pm.crumbs.itemAt(i).widget().text() for i in range(pm.crumbs.count()) if isinstance(pm.crumbs.itemAt(i).widget(), Crumb)]
        self.assertEqual(crumbs, ["KiaseCut", "Sub"])
        pm.close()

    def test_it_opens_in_the_folder_it_was_left_in(self):
        from kiasecut.ui.project_manager import SETTINGS
        sub = workspace.new_folder(self.home, "Sub")
        self.make("Inside", sub)
        QSettings(*SETTINGS).remove("pm_folder")
        pm = ProjectManager(None, self.home)
        self.assertEqual(os.path.abspath(pm.folder), os.path.abspath(self.home))
        pm.open_folder(sub)
        pm.accept()
        again = ProjectManager(None, self.home)
        self.assertEqual(os.path.abspath(again.folder), os.path.abspath(sub))
        again.accept()
        QSettings(*SETTINGS).remove("pm_folder")


class ProjectsFolderTests(Base):
    def host(self, **settings):
        import types
        from kiasecut.ui.main_window import MainWindow
        h = types.SimpleNamespace(settings=lambda: types.SimpleNamespace(value=lambda k, d=None: settings.get(k, d)),
                                  app_root=lambda: self.home)
        h.projects_root = MainWindow.projects_root.__get__(h)
        return h

    def test_a_folder_the_old_way_drifted_into_goes_back_to_its_top_folder(self):
        deep = os.path.join(self.home, "Projects", "_製圖")
        self.assertEqual(self.host().projects_root(deep), os.path.join(self.home, "Projects").replace("\\", "/"))
        self.assertEqual(self.host().projects_root(os.path.join(self.home, "Projects")), os.path.join(self.home, "Projects").replace("\\", "/"))
        self.assertEqual(self.host(project_dir_chosen=True).projects_root(deep), deep)       # (chosen on purpose: as it is)
        elsewhere = os.path.join(self.dir, "mine", "sub")
        self.assertEqual(self.host().projects_root(elsewhere), elsewhere)


class ThumbnailTests(Base):
    def red(self):
        im = QImage(16, 9, QImage.Format_RGB32)
        im.fill(QColor("#ff0000"))
        path = os.path.join(self.dir, "red.png")
        im.save(path)
        return clip("r", 0, S, media={"path": path, "width": 16, "height": 9})

    def test_from_a_frame(self):
        _, path = self.make("A")
        self.assertIsNone(thumbnail.load(path))                  # none at first
        im = QImage(1280, 720, QImage.Format_RGB32)
        im.fill(QColor("#00ff00"))
        thumbnail.save_image(im, path)
        got = thumbnail.load(path)
        self.assertEqual((got.width(), got.pixelColor(10, 10).name()), (thumbnail.WIDTH, "#00ff00"))
        thumbnail.remove(path)
        self.assertIsNone(thumbnail.load(path))

    def test_from_a_static_compound(self):
        proj, path = self.make("A")
        proj["tracks"].append({"id": "t0", "kind": "video", "name": "v", "clips": [self.red()]})
        project.link(proj)
        self.assertIsNone(thumbnail.update(proj, path))           # no _thumbnail: nothing to do
        plain = edit.make_compound(proj, proj, ["r"], None)
        with self.assertRaises(edit.EditError):                   # only a static one may be _thumbnail
            edit.rename_compound(proj, plain["compound_id"], "_thumbnail")
        proj["compounds"][plain["compound_id"]]["name"] = "_thumbnail"           # (an older file, say)
        self.assertIsNone(project.thumbnail_compound(proj))
        self.assertEqual(thumbnail.update(proj, path), "not static")
        self.assertIsNone(thumbnail.load(path))
        proj["compounds"][plain["compound_id"]]["name"] = "plain"
        st = edit.make_compound(proj, proj, [plain["id"]], 0, static=True)
        edit.rename_compound(proj, st["compound_id"], "_thumbnail")
        self.assertIs(project.thumbnail_compound(proj), st["compound"])
        self.assertEqual(thumbnail.update(proj, path), "compound")
        got = thumbnail.load(path)
        self.assertEqual(got.pixelColor(got.width() // 2, got.height() // 2).name(), "#ff0000")

    def test_taken_away_and_back(self):
        """拿掉縮圖 with a _thumbnail compound: saving does not draw it back until 套用縮圖; the
        mark goes with the project when it is renamed or copied."""
        proj, path = self.make("A")
        proj["tracks"].append({"id": "t0", "kind": "video", "name": "v", "clips": [self.red()]})
        project.link(proj)
        st = edit.make_compound(proj, proj, ["r"], 0, static=True)
        edit.rename_compound(proj, st["compound_id"], "_thumbnail")
        project.save(proj, path)
        self.assertTrue(thumbnail.has_compound(path))
        self.assertEqual(thumbnail.update(proj, path), "compound")
        thumbnail.remove(path)
        self.assertIsNone(thumbnail.load(path))
        self.assertTrue(thumbnail.is_off(path))
        self.assertEqual(thumbnail.update(proj, path), "off")               # a save leaves it away
        self.assertIsNone(thumbnail.load(path))
        copy = workspace.copy_project(path)
        self.assertTrue(thumbnail.is_off(copy))
        path = workspace.rename_project(path, "B")
        self.assertTrue(thumbnail.is_off(path))
        thumbnail.turn_on(path)                                              # 套用縮圖
        self.assertEqual(thumbnail.update(proj, path), "compound")
        self.assertIsNotNone(thumbnail.load(path))
        _, plain = self.make("C")                                            # no compound: no mark
        thumbnail.remove(plain)
        self.assertFalse(thumbnail.is_off(plain))


class SortTests(Base):
    def test_orders(self):
        from kiasecut.ui.project_manager import order
        _, b = self.make("Beta")
        _, a = self.make("Alpha")
        os.utime(b, (time.time() + 100, time.time() + 100))                 # Beta saved last
        with open(os.path.join(workspace.root_of(a), "big.bin"), "wb") as fh:
            fh.write(b"x" * 100000)                                          # Alpha's folder the biggest
        names = lambda ps: [workspace.project_name(p) for p in ps]
        self.assertEqual(names(order([a, b], "name_asc", True)), ["Alpha", "Beta"])
        self.assertEqual(names(order([a, b], "name_desc", True)), ["Beta", "Alpha"])
        self.assertEqual(names(order([a, b], "time_desc", True)), ["Beta", "Alpha"])
        self.assertEqual(names(order([a, b], "size_desc", True)), ["Alpha", "Beta"])
        dlg = ProjectManager(None, self.home, [])
        dlg.sort.setCurrentIndex(dlg.sort.findData("name_asc"))
        self.assertEqual(names(dlg.paths()), ["Alpha", "Beta"])


class LabelTests(Base):
    def test_name_and_time(self):
        proj, path = self.make("Folder A")
        proj["info"]["title"] = "我的影片"
        project.save(proj, path)
        lines = label(path).split("\n")
        self.assertEqual(lines[0], "我的影片")
        self.assertRegex(lines[1], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        proj["info"]["title"] = "  "                                         # no title: folder and time
        project.save(proj, path)
        self.assertEqual(label(path).split("\n")[0], "Folder A")
        self.assertEqual(len(label(path).split("\n")), 2)
        del proj["info"]
        project.save(proj, path)
        self.assertEqual(len(label(path).split("\n")), 2)
        with open(path, "w", encoding="utf-8") as fh:                        # unreadable: the same
            fh.write("{broken")
        self.assertEqual(label(path).split("\n")[0], "Folder A")

    def test_an_auto_save_shows_its_project_name_without_the_time(self):
        proj, _ = self.make("A")
        proj.pop("info", None)                                               # (no title)
        saves = os.path.join(self.home, workspace.AUTOSAVES)
        os.makedirs(saves)
        for stamp in ("00-10-45", "00-19-40"):
            project.save(proj, os.path.join(saves, f"owo 2026-12-16 {stamp}" + workspace.EXT))
        path = os.path.join(saves, "owo 2026-12-16 00-10-45" + workspace.EXT)
        self.assertEqual(label(path).split("\n")[0], "owo")


class DialogTests(Base):
    def test_cards_and_choices(self):
        _, a = self.make("Alpha")
        _, b = self.make("Beta")
        im = QImage(320, 180, QImage.Format_RGB32)
        im.fill(QColor("#3366ff"))
        thumbnail.save_image(im, a)
        dlg = ProjectManager(None, self.home, [])
        self.assertEqual(sorted(workspace.project_name(p) for p in dlg.paths()), ["Alpha", "Beta"])
        dlg.search.setText("alp")
        shown = [dlg.list.item(i).data(Qt.UserRole) for i in range(dlg.list.count()) if not dlg.list.item(i).isHidden()]
        self.assertEqual([workspace.project_name(p) for p in shown], ["Alpha"])
        item = next(dlg.list.item(i) for i in range(dlg.list.count()) if dlg.list.item(i).data(Qt.UserRole) == a)
        dlg.list.itemActivated.emit(item)
        self.assertEqual(dlg.choice, ("open", a))
        empty = ProjectManager(None, os.path.join(self.dir, "none"), [])
        self.assertTrue(empty.list.isHidden() and not empty.empty.isHidden())


class FolderTests(Base):
    """The manager as a small file manager: folders, rename, move, copy, delete."""

    def test_browse_folders_and_projects(self):
        _, a = self.make("A")
        group = workspace.new_folder(self.home, "客戶")
        _, b = self.make("B", group)
        folders, projects = workspace.browse(self.home)
        self.assertEqual([os.path.basename(f) for f in folders], ["客戶"])        # B's folder is not a project
        self.assertEqual([workspace.project_name(p) for p in projects], ["A"])
        self.assertEqual([workspace.project_name(p) for p in workspace.browse(group)[1]], ["B"])
        self.assertEqual(sorted(workspace.project_name(p) for p in workspace.find_all(self.home)), ["A", "B"])

    def test_rename_move_copy_delete(self):
        _, a = self.make("A")
        im = QImage(32, 18, QImage.Format_RGB32)
        im.fill(QColor("#ff0000"))
        thumbnail.save_image(im, a)
        b = workspace.rename_project(a, "Bee")
        self.assertTrue(b.endswith("/Bee/Bee.kiasecut.json") and os.path.exists(b))
        self.assertFalse(os.path.exists(a))
        self.assertIsNotNone(thumbnail.load(b))                                  # the thumbnail followed
        group = workspace.new_folder(self.home, "G")
        moved = workspace.move_project(b, group)
        self.assertEqual(os.path.dirname(os.path.dirname(moved)), group)
        copy = workspace.copy_project(moved)
        self.assertTrue(os.path.exists(copy))
        self.assertIn("副本", workspace.project_name(copy))
        self.assertEqual(project.load(copy)["format"], "kiasecut")
        gone = []
        workspace.remove_project(copy, lambda p: (gone.append(p), shutil.rmtree(p)))
        self.assertEqual(gone, [workspace.root_of(copy)])                         # its whole folder
        self.assertTrue(os.path.exists(moved))
        with self.assertRaises(ValueError):
            workspace.move_folder(group, os.path.join(group, "x"))               # not into itself

    def test_shared_folder_is_not_moved(self):
        proj, a = self.make("A")
        other = os.path.join(workspace.root_of(a), "Other" + workspace.EXT)
        project.save(proj, other)
        self.assertFalse(workspace.owns_folder(a))
        with self.assertRaises(ValueError):
            workspace.move_project(a, self.dir)
        gone = []
        workspace.remove_project(a, lambda p: (gone.append(p), os.remove(p)))
        self.assertEqual(gone, [a])                                               # just the file
        self.assertTrue(os.path.exists(other))

    def test_a_loose_project_file_does_not_own_the_folder_it_lies_in(self):
        proj, made = self.make("friend")
        downloads = os.path.join(self.dir, "Downloads")
        os.makedirs(downloads)
        for n in ("tax.pdf", "photo.jpg"):
            open(os.path.join(downloads, n), "w").close()
        loose = os.path.join(downloads, "friend" + workspace.EXT)
        project.save(proj, loose)
        self.assertFalse(workspace.owns_folder(loose))
        copy = workspace.copy_project(loose)
        self.assertEqual(os.path.dirname(copy), downloads.replace("\\", "/"))            # (the file, not the folder)
        renamed = workspace.rename_project(loose, "MyEdit")
        self.assertEqual(os.path.dirname(renamed), downloads.replace("\\", "/"))
        self.assertTrue(os.path.isfile(os.path.join(downloads, "tax.pdf")))
        gone = []
        workspace.remove_project(renamed, lambda p: (gone.append(p), os.remove(p)))
        self.assertEqual(gone, [renamed])                                         # just the file
        self.assertTrue(os.path.isdir(downloads))
        alone = os.path.join(self.home, "alone" + workspace.EXT)                  # the only thing in a folder of another name
        project.save(proj, alone)
        shutil.rmtree(workspace.root_of(made))
        self.assertFalse(workspace.owns_folder(alone))

    def test_a_project_folder_with_something_else_in_it_is_not_deleted_whole(self):
        _, a = self.make("A")
        root = workspace.root_of(a)
        for n in (".DS_Store", "Thumbs.db", "desktop.ini"):                       # (what a file manager leaves: still the project's)
            open(os.path.join(root, n), "w").close()
        self.assertTrue(workspace.owns_folder(a))
        open(os.path.join(root, "notes.txt"), "w").close()
        self.assertFalse(workspace.owns_folder(a))

    def test_the_folders_the_programs_make_in_a_project_are_its_own(self):
        """RAW/ (developed photos), KiaseLive's Fonts/ and scenes.json: with them the folder is the project's still."""
        from kiasecut import raw
        from kiaselive import pack, scenes
        for name, made in (("P", raw.FOLDER), ("Q", pack.FONTS), ("R", scenes.INDEX)):
            with self.subTest(made=made):
                _, a = self.make(name)
                root = workspace.root_of(a)
                inside = os.path.join(root, made)
                if made == scenes.INDEX:
                    open(inside, "w").close()
                else:
                    os.makedirs(inside)
                    open(os.path.join(inside, "x"), "w").close()
                self.assertTrue(workspace.owns_folder(a))
                group = workspace.new_folder(self.home, "分類")
                a = workspace.move_project(a, group)
                self.assertTrue(os.path.exists(os.path.join(group, name, made)))
                gone = []
                workspace.remove_project(a, lambda p: (gone.append(p), shutil.rmtree(p)))
                self.assertEqual(gone, [os.path.join(group, name).replace("\\", "/")])     # (nothing of it stays on the disk)

    def test_a_file_named_as_such_a_folder_is_something_else(self):
        for name, folder in (("RAW", False), ("Fonts", False), ("scenes.json", True), ("Raw photos", True)):
            with self.subTest(name=name):
                _, a = self.make("P")
                inside = os.path.join(workspace.root_of(a), name)
                if folder:
                    os.makedirs(inside)
                else:
                    open(inside, "w").close()
                self.assertFalse(workspace.owns_folder(a))
                shutil.rmtree(workspace.root_of(a))

    def test_deleting_a_whole_folder_names_it_and_is_always_asked(self):
        from unittest import mock
        from kiasecut.ui import ask
        _, a = self.make("A")
        dlg = ProjectManager(None, self.home, [])
        ask.remember("delete_project", "yes")                                     # (不再詢問 ticked once, for a file)
        self.addCleanup(ask.reset)
        it = dlg.list.item(0)
        with mock.patch("kiasecut.ui.project_manager.QMessageBox.question", return_value=QMessageBox.No) as asked, \
                mock.patch.object(ProjectManager, "trash") as trash:
            dlg.delete(it)
        self.assertEqual(asked.call_count, 1)
        self.assertIn(os.path.abspath(workspace.root_of(a)), os.path.abspath(asked.call_args[0][2].split("\n")[-1]))
        trash.assert_not_called()
        self.assertTrue(os.path.exists(a))

    def test_dialog_folders(self):
        _, a = self.make("A")
        group = workspace.new_folder(self.home, "G")
        _, b = self.make("B", group)
        dlg = ProjectManager(None, self.home, [], current=a)
        kinds = [dlg.list.item(i).data(Qt.UserRole + 1) for i in range(dlg.list.count())]
        self.assertEqual(kinds, ["folder", "project"])
        folder_item = next(dlg.list.item(i) for i in range(dlg.list.count()) if kinds[i] == "folder")
        dlg.list.itemActivated.emit(folder_item)                                 # go in
        self.assertEqual(dlg.paths(), [b])
        self.assertEqual(dlg.list.count(), 1)                                    # (no 上一層 card: the path and the tree go up)
        dlg.list.moveRequested.emit(b, self.home)                                # dragged onto the path's first level
        self.assertEqual(dlg.paths(), [])
        dlg.go_up()
        self.assertEqual(sorted(workspace.project_name(p) for p in dlg.paths()), ["A", "B"])
        self.assertTrue(dlg.moved)
        from unittest import mock
        with mock.patch("kiasecut.ui.project_manager.QMessageBox.information") as told:
            dlg.list.moveRequested.emit(a, group)                                # the open one stays
        self.assertTrue(told.called)
        self.assertTrue(os.path.exists(a))
        dlg.search.setText("b")                                                   # search sees every folder
        self.assertEqual([workspace.project_name(p) for p in dlg.paths()], ["B"])



class ProgramFoldersTests(Base):
    """The projects folder also holds the program's own folders: the auto-saves are one card, the rest are not shown."""

    def make_program_folders(self):
        proj, a = self.make("A")
        saves = os.path.join(self.home, workspace.AUTOSAVES)
        os.makedirs(saves)
        for i in range(3):
            project.save(proj, os.path.join(saves, f"A 2026-12-16 00-0{i}-00" + workspace.EXT))
        for name in workspace.PROGRAM:
            os.makedirs(os.path.join(self.home, name))
        project.save(proj, os.path.join(self.home, "auto-save-design", "x" + workspace.EXT))   # (even holding a project)
        return a, saves

    def test_auto_saves_are_one_folder_card_last_and_the_program_folders_are_not_shown(self):
        a, saves = self.make_program_folders()
        mine = workspace.new_folder(self.home, "zz")
        dlg = ProjectManager(None, self.home, [])
        rows = [(dlg.list.item(i).text().split("\n")[0], dlg.list.item(i).data(Qt.UserRole + 1)) for i in range(dlg.list.count())]
        self.assertEqual(rows, [("zz", "folder"), ("自動存檔", "autosaves"), ("A", "project")])
        tree = dlg.tree.topLevelItem(1)
        self.assertEqual([tree.child(i).text(0) for i in range(tree.childCount())], ["zz", "自動存檔"])
        dlg.open_folder(saves)
        self.assertEqual(len(dlg.paths()), 3)
        crumbs = [dlg.crumbs.itemAt(i).widget().text() for i in range(dlg.crumbs.count()) if isinstance(dlg.crumbs.itemAt(i).widget(), Crumb)]
        self.assertEqual(crumbs[-1], "自動存檔")
        self.assertEqual(dlg.tree.currentItem().text(0), "自動存檔")
        dlg.search.setText("a")                                                   # search leaves the auto-saves out
        self.assertEqual(dlg.paths(), [a])
        self.assertTrue(os.path.isdir(mine))

    def test_the_auto_save_card_takes_no_drops_and_is_not_renamed_or_deleted(self):
        a, saves = self.make_program_folders()
        dlg = ProjectManager(None, self.home, [])
        item = next(dlg.list.item(i) for i in range(dlg.list.count()) if dlg.list.item(i).data(Qt.UserRole + 1) == "autosaves")
        rect = dlg.list.visualItemRect(item)
        self.assertIsNone(dlg.list._target(rect.center()))
        dlg.list.setCurrentItem(item)
        from unittest import mock
        with mock.patch.object(dlg, "delete") as deleting:
            dlg._on_current(dlg.delete)
        self.assertFalse(deleting.called)
        self.assertTrue(os.path.isdir(saves))

    def test_a_program_folder_deeper_down_is_an_ordinary_folder(self):
        group = workspace.new_folder(self.home, "G")
        os.makedirs(os.path.join(group, "tools"))
        self.assertEqual([os.path.basename(f) for f in workspace.browse(group, self.home)[0]], ["tools"])


if __name__ == "__main__":
    unittest.main()


class SettingsButtonTests(Base):
    def test_button_and_key_open_the_settings_over_the_manager(self):
        pm = ProjectManager(None, self.home)
        self.assertFalse(pm.settings_btn.isVisible())              # (nothing to open them with)
        seen = []
        pm = ProjectManager(None, self.home, open_settings=seen.append)
        self.assertTrue(pm.settings_btn.isVisible())
        pm.settings_btn.trigger()
        self.assertEqual(seen, [pm])
        act = [a for a in pm.actions() if a.shortcuts()][0]
        self.assertEqual(act.shortcut().toString(), "Ctrl+,")
        act.trigger()
        self.assertEqual(seen, [pm, pm])
