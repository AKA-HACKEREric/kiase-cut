"""The Library moves, or the settings stay as they were, also for the next start of the program: letting it be changes neither folder, and
what was copied before something went wrong stays in the new one and is told; a folder that cannot be the Library is refused before anything is copied; the clips take the size and length of the files
they show from then on; and what is in the new folder is neither removed nor written over by opening it."""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tests  # noqa: E402,F401
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, library, project, userlib  # noqa: E402
from kiasecut.librarymove import Clash  # noqa: E402
from kiasecut.ui import library_move, missing_folder, settings_dialog  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from tests.test_library_clash import link  # noqa: E402

APP = QApplication.instance() or QApplication([])
MainWindow.show_project_manager = lambda self, *a, **k: None


def run_until(cond, seconds=20.0, still=1):
    """Whether cond() came true in time, and was so still times in a row (looked at every 20 ms)."""
    loop = QEventLoop()
    left, row = [seconds * 1000], [0]

    def tick():
        left[0] -= 20
        row[0] = row[0] + 1 if cond() else 0
        if row[0] >= still or left[0] <= 0:
            loop.quit()
        else:
            QTimer.singleShot(20, tick)
    QTimer.singleShot(0, tick)
    loop.exec()
    return row[0] >= still


def state(root):
    """{relative path: (hash, time) of a file, None of a folder} of all there is in a folder."""
    out = {}
    for d, dirs, names in os.walk(root):
        rel = library.slash(os.path.relpath(d, root))
        out.update({f"{rel}/{n}": None for n in dirs})
        for n in names:
            path = os.path.join(d, n)
            with open(path, "rb") as f:
                out[f"{rel}/{n}"] = (hashlib.sha1(f.read()).hexdigest(), os.stat(path).st_mtime_ns)
    return out


class Base(unittest.TestCase):
    """The Library is in its default place, <documents>/KiaseCut/Library, with nothing said of it in the settings."""

    def setUp(self):
        self.home = library.norm(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.patch(MainWindow, "documents_dir", lambda _win: self.home)
        self.win = self.window()
        s = self.win.settings()
        kept = {k: s.value(k) for k in s.allKeys()}
        self.addCleanup(lambda: (s.clear(), [s.setValue(k, v) for k, v in kept.items()]))
        self.root, self.old = self.home + "/KiaseCut", self.home + "/KiaseCut/Library"
        self.assertEqual((self.win.ulib.root, s.value("root_dir"), s.value("library_dir")), (self.old, None, None))
        self.asked, self.said = [], []
        self.patch(library_move.QMessageBox, "warning", lambda _w, _t, msg: self.said.append(msg))
        self.told = []                                         # [(text, detailed text)] of the windows that say what became of it

        def told(box):
            self.told.append((box.text(), box.detailedText()))
            QTimer.singleShot(0, box.accept)
            return library_move.QDialog.exec(box)
        self.patch(library_move.QMessageBox, "exec", told)

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def window(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        return win

    def put(self, path, words="x"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(words)

    def answering(self, *whats):
        whats = list(whats)

        def run(dlg):
            self.asked.append([dlg.list.topLevelItem(i).text(0) for i in range(dlg.list.topLevelItemCount())])
            QTimer.singleShot(0, (dlg.go if whats.pop(0) else dlg.no).click)
            return library_move.QDialog.exec(dlg)
        self.patch(library_move.ClashDialog, "exec", run)

    def over(self):
        self.assertTrue(run_until(lambda: self.win.library_move.moving is None))

    def quiet(self):
        """The Library has been read, and no word of a change in its folders is still to come (it takes a moment)."""
        self.assertTrue(run_until(lambda: not self.win.ul_busy and not self.win.ul_timer.isActive(), still=15))

    def start(self, new, copy=True):
        self.win.library_move.start(new, copy)
        self.over()

    def settings(self):
        s = self.win.settings()
        s.sync()
        return {k: s.value(k) for k in s.allKeys() if k not in ("settings_page", "settings_size")}

    def with_settings(self, do):
        """do(the 設定 window) while it is open."""
        with mock.patch("kiasecut.ui.main_window.SettingsDialog.exec", do):
            self.win.open_settings()
        self.over()

    def is_still_at_the_old(self):
        self.assertEqual((self.win.ulib.root, self.win.library_root()), (self.old, self.old))
        self.assertEqual(self.window().ulib.root, self.old)                 # (the program started again)


class SettingsTests(Base):
    """根資料夾 changed: the Library's field follows it."""

    def setUp(self):
        super().setUp()
        self.with_settings(lambda dlg: (dlg.apply_btn.setEnabled(True), dlg._accept()))      # (everything the dialog writes is there from here on)
        self.put(self.old + "/sounds/ding.wav", "ours")
        self.put(self.old + "/sounds/other.wav", "only ours")
        self.other = self.home + "/root2"
        self.new = self.other + "/Library"
        self.put(self.new + "/sounds/ding.wav", "the one there")
        self.quiet()
        self.before = self.settings(), state(self.old), state(self.other)
        self.assertNotIn("library_dir", self.before[0])

    def nothing_changed(self):
        self.quiet()
        self.assertEqual(self.settings(), self.before[0])
        self.assertEqual((state(self.old), state(self.other)), self.before[1:])
        self.is_still_at_the_old()
        self.assertEqual((self.settings(), state(self.other)), (self.before[0], self.before[2]))

    def new_root(self, dlg):
        dlg.root.setText(self.other)
        self.assertEqual(dlg.library.text(), self.new)

    def typed(self, dlg, text):
        """根資料夾 typed letter by letter over what is there (all of it selected), and left."""
        for n in range(len(text) + 1):
            dlg.root.setText(text[:n])
        dlg.root.editingFinished.emit()

    def test_new_projects_go_with_it(self):
        """新專案預設位置, where it was the old root folder's own: Projects in the new one, or where that one's projects are."""
        lone, full, both = (f"{self.home}/{name}" for name in ("lone", "full", "both"))
        self.put(lone + "/auto-save/film.kiasecut.json", "{}")               # (an auto-save is no project of its own)
        self.put(full + "/film/film.kiasecut.json", "{}")
        self.put(both + "/film/film.kiasecut.json", "{}")
        os.makedirs(both + "/Projects")

        def do(dlg):
            for was in (self.root + "/Projects", self.root):
                dlg.projects.setText(was)
                for new, want in ((lone, "lone/Projects"), (full, "full"), (both, "both/Projects"), (lone + "//", "lone/Projects"), (self.root, None)):
                    with self.subTest(was=was, new=new):
                        self.typed(dlg, new)
                        self.assertEqual(dlg.projects.text(), f"{self.home}/{want}" if want else was)
                        self.assertEqual(library.norm(dlg.library.text()), library.norm(new) + "/Library")
            for own in (self.home + "/films", self.home + "/Projects", self.root + "/Projects/films"):          # (a place of the user's own stays)
                with self.subTest(own=own):
                    dlg.projects.setText(own)
                    self.typed(dlg, lone)
                    self.assertEqual(dlg.projects.text(), own)
                    self.typed(dlg, self.root)
            dlg.discard()
        self.with_settings(do)

    def test_new_projects_are_where_the_field_says(self):
        """... with nothing but auto-saves in the new root folder too; and back at one that was applied, it is that one's."""
        lone, next_ = self.home + "/lone", self.home + "/next"
        self.put(lone + "/auto-save/film.kiasecut.json", "{}")

        def do(dlg):
            dlg.projects.setText(self.home + "/films")
            dlg.apply()
            self.over()
            dlg.projects.setText(self.root)
            for root in (lone, next_, lone):
                self.typed(dlg, root)
                dlg.apply()
                self.over()
                self.assertEqual(dlg.projects.text(), root + "/Projects")
                self.assertEqual(self.win.default_location(), root + "/Projects")
            dlg.discard()
        self.with_settings(do)

    def test_grouped_projects_stay_in_the_manager(self):
        """Nothing was ever said of where projects are, and those there are lie in a folder of folders, beside auto-saves."""
        self.put(self.root + "/auto-save/film.kiasecut.json", "{}")
        self.put(self.root + "/group/film/film.kiasecut.json", "{}")
        self.win.settings().remove("project_dir")
        shutil.rmtree(self.root + "/Projects", ignore_errors=True)
        self.assertEqual(library.norm(self.win.default_location()), self.root)

    def test_where_projects_lie(self):
        for name, want in (("film/film", True), ("film", True), ("group/film/film", False), ("KiaseCut/auto-save/film", False),
                           ("KiaseCut/film/film", False), ("auto-save/film", False), ("preset/film", False),
                           ("Library/a/film", False), ("Projects/film/film", False)):
            with self.subTest(name=name):
                root = f"{self.home}/r-{name.replace('/', '-')}"
                self.put(f"{root}/{name}.kiasecut.json", "{}")
                self.assertEqual(settings_dialog.workspace.has_projects(root), want)
        self.assertFalse(settings_dialog.workspace.has_projects(self.home + "/nowhere"))

    def test_a_projects_folder_that_cannot_be_made(self):
        """The rest of the settings are applied, and why is written down."""
        self.put(self.home + "/a file")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.with_settings(lambda dlg: (dlg.projects.setText(self.home + "/a file/films"), dlg._accept()))
        self.assertIn("a file/films", err.getvalue())
        self.assertIn("a file/films", self.win.statusBar().currentMessage())
        self.assertEqual(self.win.settings().value("project_dir"), self.home + "/a file/films")

    def test_what_was_followed_before_is_forgotten_once_applied(self):
        a, films = self.root, self.home + "/films"

        def do(dlg):
            dlg.projects.setText(a + "/Projects")
            for root in (self.home + "/b", a):
                self.typed(dlg, root)
            dlg.projects.setText(films)
            self.typed(dlg, self.home + "/c")
            dlg.apply()
            self.over()
            dlg.projects.setText(a + "/Projects")
            self.typed(dlg, self.home + "/d")
            self.assertEqual(dlg.projects.text(), a + "/Projects")
            dlg.discard()
        self.with_settings(do)

    def test_the_disk_is_not_read_for_each_letter(self):
        with mock.patch.object(settings_dialog.workspace, "has_projects", wraps=settings_dialog.workspace.has_projects) as read:
            self.with_settings(lambda dlg: (read.reset_mock(), self.typed(dlg, self.other), self.assertEqual(read.call_count, 1), dlg.discard()))

    def test_a_whole_disk(self):
        got = [settings_dialog._in_root(root, name) for root in ("K:\\", "K:/", "/") for name in ("Projects", "")]
        self.assertEqual(got, ["K:/Projects", "K:/", "K:/Projects", "K:/", "/Projects", "/"])

    def test_cancelled(self):
        self.answering(False)
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        self.assertEqual(self.asked, [["sounds/ding.wav"]])
        self.nothing_changed()

    def test_what_was_let_go_of_with_it_is_said(self):
        """根資料夾 and 新專案預設位置 were changed too, and are what they were."""
        self.answering(False, False)
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg.projects.setText(self.home + "/films"), dlg._accept()))
        said = self.win.statusBar().currentMessage()
        for part in ("Library 沒有搬", "根資料夾", "新專案預設位置"):
            self.assertIn(part, said)
        self.win.statusBar().clearMessage()
        self.with_settings(lambda dlg: (dlg.library.setText(self.new), dlg._accept()))       # (the Library alone: nothing to add)
        self.assertEqual((len(self.asked), self.win.statusBar().currentMessage()), (2, ""))

    def test_cancelled_with_the_settings_still_open(self):
        """The fields go back with it, so 確定 has nothing to change either."""
        self.answering(False)

        def do(dlg):
            was = dlg.root.text(), dlg.library.text(), dlg.projects.text()
            self.new_root(dlg)
            dlg.apply()
            self.over()
            self.assertEqual((dlg.root.text(), dlg.library.text(), dlg.projects.text()), was)
            self.assertFalse(dlg.changed())
            dlg._accept()
        self.with_settings(do)
        self.assertEqual(len(self.asked), 1)
        self.nothing_changed()

    def test_the_copying_fails(self):
        self.answering(True)
        for name in ("a", "b", "c", "d"):
            self.put(f"{self.old}/videos/{name}.mp4", f"ours {name}")
        self.quiet()
        old, theirs = state(self.old), state(self.other)
        real = library.copy_new

        def copy(src, dst):
            if src.endswith("c.mp4"):
                raise OSError(28, "No space left on device")
            return real(src, dst)
        with mock.patch.object(library, "copy_new", copy):
            self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        (text, names), = self.told
        self.assertEqual(self.settings(), self.before[0])
        self.assertEqual(state(self.old), old)
        there = state(self.other)
        self.assertEqual({k: there.get(k) for k in theirs}, theirs)
        came = {k[len("Library/"):]: v for k, v in there.items() if k not in theirs}
        files = [k for k, v in came.items() if v is not None]
        self.assertTrue({"sounds/other.wav", "videos/a.mp4", "videos/b.mp4"} <= set(files) and "videos/d.mp4" not in files, files)
        self.assertEqual(sorted(names.splitlines()), sorted(k if v is not None else k + "/" for k, v in came.items()))      # (all there is, and no more)
        for part in ("videos/c.mp4", "磁碟空間不夠", f"{len(files)} 個檔案", self.new, "設定沒有變", self.old):
            self.assertIn(part, text)
        self.is_still_at_the_old()

    def test_not_moved_after_the_copying(self):
        """不搬 when more of the same names turned up: told the same."""
        self.answering(True, False)
        real = library_move.Move.copy

        def copy(move):
            out = real(move)
            return out + [Clash("sounds/late.wav", (1, 0), (2, 0))]
        with mock.patch.object(library_move.Move, "copy", copy):
            self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        (text, names), = self.told
        came = [k for k, v in state(self.other).items() if v is not None and k not in self.before[2]]
        for part in (f"{len(came)} 個檔案", self.new, "設定沒有變", self.old):
            self.assertIn(part, text)
        self.assertNotIn("出錯", text)
        self.assertIn("sounds/other.wav", names)
        self.assertEqual(self.settings(), self.before[0])
        self.is_still_at_the_old()

    def test_the_check_fails(self):
        self.patch(library_move.Move, "check", mock.Mock(side_effect=OSError(13, "Permission denied")))
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        (text, names), = self.told
        for part in ("沒有權限", "沒有複製任何檔案", "設定沒有變"):
            self.assertIn(part, text)
        self.assertEqual(names, "")
        self.nothing_changed()

    def test_a_link_that_leads_nowhere(self):
        """Said before the copying; the rest is copied and the Library moves."""
        gone = self.home + "/gone"
        os.makedirs(gone)
        os.makedirs(self.old + "/videos", exist_ok=True)
        link(gone, self.old + "/videos/a.mp4")
        os.rmdir(gone)
        self.put(self.old + "/videos/b.mp4", "ours")
        os.remove(self.new + "/sounds/ding.wav")
        self.quiet()
        theirs = state(self.other)
        self.answering(False)
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        self.assertEqual((self.asked, self.told, self.settings(), state(self.other)), ([["videos/a.mp4"]], [], self.before[0], theirs))
        self.answering(True)
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        self.assertEqual((self.asked[1:], self.told, self.win.ulib.root), ([["videos/a.mp4"]], [], self.new))
        self.assertEqual(sorted(os.listdir(self.new + "/videos")), ["b.mp4"])
        self.assertTrue(os.path.lexists(self.old + "/videos/a.mp4"))

    def test_nothing_is_written_before_the_answer(self):
        """(The program may be gone before it comes.)"""
        met = []
        self.answering(False)
        real = library_move.ClashDialog.exec
        self.patch(library_move.ClashDialog, "exec", lambda dlg: (met.append(self.settings()), real(dlg))[1])
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        self.assertEqual(met, [self.before[0]])

    def test_agreed(self):
        self.answering(True)
        self.with_settings(lambda dlg: (self.new_root(dlg), dlg._accept()))
        self.assertEqual((self.win.ulib.root, self.win.app_root(), self.win.library_root()), (self.new, self.other, self.new))
        self.assertEqual(self.window().ulib.root, self.new)

    def test_the_root_alone(self):
        """The Library's field set back to where it is: it stays there, also the next time."""
        def do(dlg):
            self.new_root(dlg)
            dlg.library.setText(self.old)
            dlg._accept()
        self.with_settings(do)
        self.assertEqual((self.asked, self.win.app_root()), ([], self.other))
        self.is_still_at_the_old()


class RefusedTests(Base):
    def test_a_file_where_a_category_goes(self):
        """Told at the start, with and without copying; nothing is half moved."""
        new = self.home + "/new"
        self.put(self.old + "/videos/a.mp4", "ours")
        self.put(new + "/videos", "a file of the user's")
        self.quiet()
        before = self.settings(), state(self.old), state(new)
        stayed = []
        self.win.library_move.stayed.connect(lambda *a: stayed.append(a))
        met = []
        self.answering(True, True)
        self.patch(missing_folder, "ask_missing_folder", lambda *a: (met.append(a), (missing_folder.IGNORE, ""))[1])
        for copy in (True, False):
            with self.subTest(copy=copy):
                self.said.clear(), stayed.clear()
                self.start(new, copy)
                self.assertEqual((len(self.said), self.asked, met, stayed), (1, [], [], [(new, self.old)]))
                self.assertIn("「videos」", self.said[0])
                self.assertEqual((self.settings(), state(self.old), state(new)), before)
                self.is_still_at_the_old()

    def test_it_cannot_be_used_after_all(self):
        """略過 when the folder turns out not to be usable: the settings do not name it."""
        new, stayed = self.home + "/new", []
        self.win.library_move.stayed.connect(lambda *a: stayed.append(a))
        self.patch(missing_folder, "ask_missing_folder", lambda *_a: (missing_folder.IGNORE, ""))
        before = self.settings()
        with mock.patch.object(userlib, "ensure_layout", side_effect=OSError("read only")):
            self.start(new)
        self.assertEqual((self.settings(), stayed), (before, [(new, self.old)]))
        self.is_still_at_the_old()


class AnotherFolderTests(Base):
    """The files are copied, the new folder then turns out not to be usable, and 選擇其他目錄… is answered with a third one."""

    def setUp(self):
        super().setUp()
        self.new, self.third = self.home + "/new", self.home + "/third"
        self.put(self.old + "/sounds/ding.wav", "ours")
        self.put(self.old + "/presets/復古錄影帶.kcfx", "changed by the user")
        self.put(self.third + "/own.txt", "the user's")
        self.quiet()
        self.choose, self.met = self.third, []
        self.answering(False)                                  # (nothing is asked, but where a test says so)
        real = userlib.ensure_layout

        def layout(folder):
            if library.norm(folder) == self.new:
                raise OSError("gone")
            real(folder)
        self.patch(userlib, "ensure_layout", layout)
        self.patch(missing_folder, "ask_missing_folder", lambda _w, _t, path, _d: (self.met.append(path), (missing_folder.OTHER, self.choose))[1])
        p = project.new(320, 180, 10)
        library.place_item(p, {"name": "ding.wav", "path": self.old + "/sounds/ding.wav", "folder": None, "kind": "audio", "duration_us": 1_000_000}, None, 0)
        project.refresh_duration(p)
        self.win.set_project(p)
        self.before = state(self.old), state(self.third), self.settings()

    def paths(self):
        return [c["media"]["path"] for c in project.all_clips(self.win.proj)]

    def untouched(self):
        after = state(self.old)
        self.assertEqual({k: v for k, v in after.items() if k != "./" + userlib.INDEX}, {k: v for k, v in self.before[0].items() if k != "./" + userlib.INDEX})
        after = state(self.third)
        self.assertEqual({k: after.get(k) for k in self.before[1]}, self.before[1])

    def told_of_the_first(self):
        """Once, when it is over and known what became of the Library."""
        (text, names), = self.told
        self.assertIn(self.new, text)
        self.assertNotIn("沒有複製任何檔案", text)
        self.assertIn(self.new + "/sounds/ding.wav", names.splitlines())
        return text
        self.assertTrue(os.path.isfile(self.new + "/sounds/ding.wav"))

    def test_the_files_are_copied_there(self):
        self.start(self.new)
        self.assertEqual((self.asked, self.met, self.win.ulib.root, self.win.library_root()), ([], [self.new], self.third, self.third))
        self.assertEqual(self.paths(), [self.third + "/sounds/ding.wav"])
        for rel, words in (("sounds/ding.wav", "ours"), ("presets/復古錄影帶.kcfx", "changed by the user")):
            with open(f"{self.third}/{rel}", encoding="utf-8") as f:
                self.assertEqual(f.read(), words)
        self.assertIn("Library 已改為 " + self.third, self.told_of_the_first())
        self.untouched()
        self.assertEqual(self.window().ulib.root, self.third)

    def test_its_own_files_are_asked_about(self):
        self.put(self.third + "/sounds/ding.wav", "the third's")
        self.before = self.before[0], state(self.third), self.before[2]
        self.answering(False)
        stayed = []
        self.win.library_move.stayed.connect(lambda *a: stayed.append(a))
        self.start(self.new)
        self.assertEqual((self.asked, stayed), ([["sounds/ding.wav"]], [(self.new, self.old)]))
        self.assertIn("Library 沒有搬", self.told_of_the_first())
        self.assertEqual((state(self.third), self.settings()), self.before[1:])
        self.assertEqual(self.paths(), [self.old + "/sounds/ding.wav"])
        self.untouched()
        self.is_still_at_the_old()

    def test_the_old_library_is_chosen(self):
        self.choose = self.old
        self.start(self.new)
        text = self.told_of_the_first()
        self.assertIn("同一個資料夾", text)
        self.assertIn("Library 沒有搬", text)
        self.assertEqual(self.said, [])
        self.untouched()
        self.assertEqual(self.settings(), self.before[2])
        self.is_still_at_the_old()

    def the_old_one_goes_too(self, gone):
        """Both were on the drive that was unplugged: gone() while the question is up. Nothing can be copied, so nothing is moved or said to be."""
        self.put(self.third + "/sounds/ding.wav", "the third's")
        self.before = self.before[0], state(self.third), self.before[2]
        ask, stayed = missing_folder.ask_missing_folder, []
        self.win.library_move.stayed.connect(lambda *a: stayed.append(a))
        self.patch(missing_folder, "ask_missing_folder", lambda *a: (gone(), ask(*a))[1])
        self.win.dirty = False
        self.start(self.new)
        text = self.told_of_the_first()
        for part in ("Library 沒有搬", "現在讀不到", self.old):
            self.assertIn(part, text)
        for part in ("改成", "都還在", "已改為"):
            self.assertNotIn(part, text)
        self.assertEqual((self.asked, stayed, self.win.dirty), ([], [(self.new, self.old)], False))
        self.assertEqual((state(self.third), self.settings()), self.before[1:])
        self.assertEqual((self.win.ulib.root, self.paths()), (self.old, [self.old + "/sounds/ding.wav"]))

    def test_the_old_library_is_gone_too(self):
        self.the_old_one_goes_too(lambda: os.rename(self.old, self.home + "/unplugged"))

    def test_the_old_library_is_an_empty_folder_by_now(self):
        """(What a drive was mounted on.)"""
        self.the_old_one_goes_too(lambda: (os.rename(self.old, self.home + "/unplugged"), os.makedirs(self.old)))

    def test_only_folders_were_made_there(self):
        """Its files were there already: said so, and the names in the list are explained."""
        shutil.copytree(self.old, self.new)
        os.makedirs(self.old + "/videos/empty")
        self.start(self.new)
        (text, names), = self.told
        self.assertIn("空的資料夾", text)
        self.assertEqual(names.splitlines(), [self.new + "/videos/empty/"])
        self.assertEqual(self.win.ulib.root, self.third)

    def with_the_settings_still_open(self, copy):
        """Their Library field names the folder it is in, and 確定 has nothing more to change."""
        def do(dlg):
            dlg.library.setText(self.new)
            dlg.copy.setChecked(copy)
            dlg.apply()
            self.over()
            self.assertEqual((dlg.library.text(), dlg.root.text(), dlg.changed()), (self.third, self.root, False))
            dlg._accept()
        self.with_settings(do)
        self.assertEqual((self.win.ulib.root, self.met), (self.third, [self.new]))
        self.assertEqual(os.path.exists(self.third + "/sounds/ding.wav"), copy)

    def test_with_the_settings_still_open(self):
        self.with_the_settings_still_open(True)

    def test_with_the_settings_still_open_and_nothing_copied(self):
        self.with_the_settings_still_open(False)


class NotReadTests(Base):
    def test_the_library_cannot_be_read_at_the_start(self):
        """複製 was ticked while the Library was there: it is not moved without its files. Without 複製 it is (that is the way out)."""
        self.quiet()
        new, before = self.home + "/new", self.settings()
        os.rename(self.old, self.home + "/unplugged")
        self.start(new)
        (text, _names), = self.told
        self.assertIn("現在讀不到", text)
        self.assertNotIn("都還在", text)
        self.assertEqual((self.settings(), self.win.ulib.root, os.path.exists(new)), (before, self.old, False))
        self.start(new, False)
        self.assertEqual(self.win.ulib.root, new)

    def left(self, *rels):
        self.put(self.old + "/sounds/ding.wav", "ours")
        for rel in rels:
            self.put(f"{self.old}/{rel}", "half")
        self.quiet()
        before = state(self.old)
        self.start(self.home + "/new")
        self.assertEqual((self.win.ulib.root, self.told, self.asked), (self.home + "/new", [], []))
        self.assertEqual({k: v for k, v in state(self.old).items() if k in before}, before)
        return self.win.statusBar().currentMessage()

    def test_what_was_left_out_is_said(self):
        """Copies that were cut off stay in the old folder, which is not looked through any more."""
        said = self.left("videos/.kc-abcd1234.part", ".kc-0123abcd.part/a.kcsfx")
        for part in ("2 個", self.old, "videos/.kc-abcd1234.part", ".kc-0123abcd.part"):
            self.assertIn(part, said)

    def test_many_that_were_left_out(self):
        said = self.left(*(f"videos/.kc-abcd123{i}.part" for i in range(5)))
        self.assertIn("5 個", said)
        self.assertTrue(said.endswith("videos/.kc-abcd1232.part…）"), said)

    def test_and_nothing_when_there_was_none(self):
        self.assertEqual(self.left(), f"Library 已改為 {self.home}/new")


class UnusedTests(Base):
    """A project is changed by the move only when it, or its undo history, has files of the Library."""

    def moved(self, *paths, drawn=False, undone=False):
        p = project.new(320, 180, 10)
        for path in paths:
            library.place_item(p, {"name": "ding.wav", "path": path, "folder": None, "kind": "audio", "duration_us": 1_000_000}, None, 0)
        project.refresh_duration(p)
        if drawn:                                            # (what a built-in asset is drawn as)
            next(iter(project.all_clips(p)))["asset"] = {"family": "solid"}
        self.win.set_project(p)
        if undone:
            self.win.apply_root("刪除", lambda root: [t["clips"].clear() for c in root["compounds"].values() for t in c["tracks"]] and None)
            p = self.win.proj
            p["library"]["items"] = []
        self.win.dirty = False
        self.start(self.home + "/new")
        self.assertEqual(self.win.ulib.root, self.home + "/new")
        self.assertIn("Library 已改為", self.win.statusBar().currentMessage())
        return self.win.dirty

    def test_none(self):
        self.put(self.home + "/elsewhere/ding.wav")
        self.put(self.old + "/sounds/ding.wav")
        self.assertFalse(self.moved(self.home + "/elsewhere/ding.wav"))

    def test_one(self):
        self.put(self.old + "/sounds/ding.wav")
        self.assertTrue(self.moved(self.old + "/sounds/ding.wav"))
        self.assertEqual([c["media"]["path"] for c in project.all_clips(self.win.proj)], [self.home + "/new/sounds/ding.wav"])

    def test_one_the_program_drew(self):
        """(A saved compound brings the pictures of its built-in assets along.)"""
        self.put(self.old + "/compounds/.media/1/ding.wav")
        self.assertTrue(self.moved(self.old + "/compounds/.media/1/ding.wav", drawn=True))
        self.assertEqual([c["media"]["path"] for c in project.all_clips(self.win.proj)], [self.home + "/new/compounds/.media/1/ding.wav"])

    def test_one_that_only_the_undo_history_has(self):
        self.put(self.old + "/sounds/ding.wav")
        self.assertTrue(self.moved(self.old + "/sounds/ding.wav", undone=True))
        self.assertEqual(list(project.all_clips(self.win.proj)), [])
        self.win.do_undo()
        self.assertEqual([c["media"]["path"] for c in project.all_clips(self.win.proj)], [self.home + "/new/sounds/ding.wav"])


class MeasuredTests(Base):
    """The new folder's picture is wider than the old one's, its sound shorter."""

    def setUp(self):
        super().setUp()
        self.new = self.home + "/new"
        for root, size, seconds in ((self.old, (100, 100), 4), (self.new, (400, 100), 1)):
            os.makedirs(root + "/images", exist_ok=True)
            os.makedirs(root + "/sounds", exist_ok=True)
            Image.new("RGB", size, "red").save(root + "/images/p.png")
            Image.new("RGB", size, "blue").save(root + "/images/undone.png")
            with wave.open(root + "/sounds/s.wav", "wb") as w:
                w.setparams((1, 2, 8000, 0, "NONE", ""))
                w.writeframes(b"\0\0" * 8000 * seconds)
        Image.new("RGB", (30, 20), "green").save(self.old + "/images/ours.png")
        p = project.new(320, 180, 10)
        for rel in ("images/p.png", "images/ours.png", "sounds/s.wav"):
            path = f"{self.old}/{rel}"
            library.place_item(p, {"name": rel, "path": path, "folder": None, **library.probe(path)}, None, 0)
        project.refresh_duration(p)
        self.win.set_project(p)
        path = self.old + "/images/undone.png"
        self.win.apply_root("加入", lambda root: library.place_item(root, {"name": "undone", "path": path, "folder": None, **library.probe(path)}, None, 0) and None)
        self.win.do_undo()

    def media(self):
        out = {}
        for c in project.all_clips(self.win.proj):
            m = c["media"]
            self.assertTrue(m["path"].startswith(self.new + "/"), m["path"])
            out[m["path"][len(self.new) + 1:]] = (m["width"], m["height"]) if "width" in m else m["duration_us"]
        return out

    def check(self):
        self.assertEqual(self.media(), {"images/p.png": (400, 100), "images/ours.png": (30, 20), "sounds/s.wav": 1_000_000})
        self.win.do_redo()                                     # (a picture that only the history has)
        self.assertEqual(self.media()["images/undone.png"], (400, 100))

    def test_kept(self):
        self.answering(True)
        self.start(self.new)
        self.assertEqual(self.asked, [["images/p.png", "images/undone.png", "sounds/s.wav"]])
        self.check()

    def test_moved_without_copying(self):
        Image.new("RGB", (30, 20), "green").save(self.new + "/images/ours.png")
        self.start(self.new, False)
        self.check()

    def test_one_that_cannot_be_read(self):
        """It is said, and the Library moves all the same."""
        with open(self.new + "/images/p.png", "wb") as f:
            f.write(b"no picture")
        self.answering(True)
        self.start(self.new)
        self.assertEqual(self.media()["images/p.png"], (100, 100))
        self.assertEqual(self.media()["sounds/s.wav"], 1_000_000)
        self.assertIn("p.png", self.win.statusBar().currentMessage())


class OpenedTests(Base):
    def test_all_that_was_there_stays(self):
        """A Library that older versions used and the user filled: opened, read, and left as it was - but for the program's own index."""
        new = self.home + "/new"
        os.makedirs(new + "/filters")
        shutil.copyfile(fx.TEMPLATE_PATH, new + "/filters/Example.glsl")
        for rel in ("filters/FORMAT.md", "filters/Example.glsl.txt", "filters/mine/a.glsl", "presets/復古錄影帶.kcfx", "presets/.sound/old.kcsfx",
                    "sounds/no sound.wav", "textstyles/t.json", "compounds/c.kccomp", "compounds/.media/1/p.png", "transitions/t.kccomp",
                    "shapes/s.kcpath", "notes.txt", "own folder/.hidden", ".kc-abcdefgh.part", ".soundpresets.part/a.kcsfx"):
            self.put(f"{new}/{rel}", f"the user's {rel}")
        self.put(new + "/" + userlib.INDEX, json.dumps({"D:/elsewhere/a.mp4": {"key": [1, 1.0], "info": {"kind": "video"}}}))
        shutil.rmtree(self.old)
        os.makedirs(self.old)
        before = state(new)
        self.start(new)
        self.assertEqual((self.said, self.asked, self.win.ulib.root), ([], [], new))
        self.quiet()
        after = state(new)
        index = "./" + userlib.INDEX
        self.assertEqual({k: after.get(k) for k in before if k != index}, {k: v for k, v in before.items() if k != index})
        with open(f"{new}/{userlib.INDEX}", encoding="utf-8") as f:
            self.assertIn("D:/elsewhere/a.mp4", json.load(f))


if __name__ == "__main__":
    unittest.main()
