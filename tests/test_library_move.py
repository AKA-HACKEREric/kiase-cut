"""設定 → Library 位置: LibraryMove (ui/library_move.py) moves the Library, and asks about the
files the new folder has under the same names. (What is copied then: test_library_clash.py.)"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QSettings, QTimer  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtWidgets import QApplication, QProgressDialog, QPushButton  # noqa: E402

from kiasecut import library, project  # noqa: E402
from kiasecut.librarymove import Clash  # noqa: E402
from kiasecut.ui import library_move  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
MainWindow.show_project_manager = lambda self, *a, **k: None


def run_until(cond, seconds=10.0):
    loop = QEventLoop()
    end = [seconds * 1000]

    def tick():
        end[0] -= 50
        if cond() or end[0] <= 0:
            loop.quit()
        else:
            QTimer.singleShot(50, tick)
    QTimer.singleShot(0, tick)
    loop.exec()


class LibraryMoveTests(unittest.TestCase):
    def tearDown(self):
        shutil.rmtree(os.path.join(HOME, "Moved"), ignore_errors=True)

    def check(self, copy):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        errors = []
        old_hook = sys.excepthook
        sys.excepthook = lambda *a: errors.append(a[1])
        self.addCleanup(setattr, sys, "excepthook", old_hook)
        new = os.path.join(HOME, "Moved", "copy" if copy else "plain")
        win.library_move.start(new, copy)
        run_until(lambda: errors or win.ulib and library.norm(win.ulib.root) == library.norm(new))
        self.assertEqual(errors, [])
        self.assertEqual(library.norm(win.ulib.root), library.norm(new))
        self.assertIn(library.norm(new), win.statusBar().currentMessage())

    def test_move_without_copying(self):
        self.check(False)

    def test_move_with_copying(self):
        self.check(True)


class AskTests(unittest.TestCase):
    """ding.wav is in both folders, another file in each."""

    def setUp(self):
        self.home = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        self.old, self.new = self.home + "/old", self.home + "/new"
        win.settings().setValue("library_dir", self.old)
        self.addCleanup(win.settings().remove, "library_dir")
        self.assertTrue(win.apply_library_root(self.old))
        self.put(self.old, "ours")
        self.put(self.new, "the one there")
        self.asked, self.said = [], []
        for owner, name, new in ((library_move.QMessageBox, "critical", lambda _w, _t, msg: self.said.append(msg)),
                                 (library_move.QMessageBox, "warning", lambda _w, _t, msg: self.said.append(msg))):
            p = mock.patch.object(owner, name, new)
            p.start()
            self.addCleanup(p.stop)

    def put(self, root, words, name="ding.wav"):
        os.makedirs(root + "/sounds", exist_ok=True)
        with open(f"{root}/sounds/{name}", "w") as f:
            f.write(words)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def there(self, name="ding.wav"):
        return self.read(f"{self.new}/sounds/{name}")

    def answering(self, *whats):
        """The question is answered with these, one after the other (True: go on, False: 取消)."""
        whats = list(whats)

        def run(dlg):
            self.asked.append([dlg.list.topLevelItem(i).text(0) for i in range(dlg.list.topLevelItemCount())])
            QTimer.singleShot(0, (dlg.go if whats.pop(0) else dlg.no).click)
            return library_move.QDialog.exec(dlg)
        p = mock.patch.object(library_move.ClashDialog, "exec", run)
        p.start()
        self.addCleanup(p.stop)

    def start(self):
        self.win.library_move.start(self.new, True)
        run_until(lambda: self.win.library_move.moving is None)
        self.assertIsNone(self.win.library_move.moving)

    def is_at(self, root):
        self.assertEqual((library.slash(self.win.ulib.root), str(self.win.settings().value("library_dir"))), (root, root))

    def tree(self, root):
        """{relative path: what is in it} of a folder (without the index the program keeps for itself)."""
        return {library.slash(os.path.relpath(os.path.join(d, n), root)): self.read(os.path.join(d, n))
                for d, _dirs, names in os.walk(root) for n in names if n.endswith(".wav")}

    def test_kept_and_the_clips_use_it(self):
        """What was not copied stays in the old folder, as does the rest of it."""
        self.put(self.old, "only ours", "other.wav")
        p = project.new(320, 180, 10)
        library.place_item(p, {"name": "ding.wav", "path": self.old + "/sounds/ding.wav", "folder": None, "kind": "audio", "duration_us": 1_000_000}, None, 0)
        project.refresh_duration(p)
        self.win.set_project(p)
        self.answering(True)
        self.start()
        self.assertEqual(self.asked, [["sounds/ding.wav"]])
        self.assertEqual(self.tree(self.new), {"sounds/ding.wav": "the one there", "sounds/other.wav": "only ours"})
        self.assertEqual(self.tree(self.old), {"sounds/ding.wav": "ours", "sounds/other.wav": "only ours"})
        self.is_at(self.new)
        self.assertEqual([c["media"]["path"] for c in project.all_clips(self.win.proj)], [self.new + "/sounds/ding.wav"])

    def test_cancelled(self):
        self.put(self.old, "only ours", "other.wav")
        self.answering(False)
        self.start()
        self.assertEqual((self.there(), os.listdir(self.new), os.listdir(self.new + "/sounds")), ("the one there", ["sounds"], ["ding.wav"]))
        self.is_at(self.old)

    def test_the_check_is_cancelled(self):
        """取消 while the files are compared: nothing is asked and nothing written."""
        self.put(self.old, "only ours", "other.wav")
        self.answering()

        def check(move):
            end = time.monotonic() + 10
            while not move.stop and time.monotonic() < end:
                time.sleep(0.01)
            return real(move)
        real = library_move.Move.check
        QTimer.singleShot(200, lambda: [d.findChild(QPushButton).click() for d in self.win.findChildren(QProgressDialog)])      # (it comes up after some seconds)
        with mock.patch.object(library_move.Move, "check", check):
            self.start()
        self.assertEqual((self.asked, self.said, os.listdir(self.new + "/sounds")), ([], [], ["ding.wav"]))
        self.is_at(self.old)

    def test_one_that_turns_up_later(self):
        """Left alone and told; the Library moves only when the user says so."""
        self.put(self.old, "ours", "late.wav")
        real = library_move.Move.copy

        def copy(move):
            self.put(self.new, "came later", "late.wav")
            return real(move)
        for go in (False, True):
            with self.subTest(go), mock.patch.object(library_move.Move, "copy", copy):
                self.asked.clear()
                self.answering(True, go)
                self.start()
                self.assertEqual(self.asked, [["sounds/ding.wav"], ["sounds/late.wav"]])
                self.assertEqual((self.there(), self.there("late.wav")), ("the one there", "came later"))
                self.is_at(self.new if go else self.old)
                os.remove(self.new + "/sounds/late.wav")

    def test_cancelled_with_the_settings_still_open(self):
        """套用, 取消 in the question, then 確定: the dialog does not take the new folder for the Library (it would go there without copying)."""
        self.answering(False)
        applied = []

        def settings(dlg):
            dlg.library.setText(self.new)
            dlg.apply()
            run_until(lambda: self.win.library_move.moving is None)
            self.assertEqual((dlg.library.text(), dlg.changed()), (self.old, False))
            dlg.applied.connect(applied.append)
            dlg._accept()
        with mock.patch("kiasecut.ui.main_window.SettingsDialog.exec", settings):
            self.win.open_settings()
        run_until(lambda: self.win.library_move.moving is None)
        self.assertEqual([v["library"] for v in applied], [self.old])
        self.assertEqual(self.asked, [["sounds/ding.wav"]])
        self.is_at(self.old)

    def test_a_place_inside_the_library(self):
        self.win.library_move.start(self.old + "/in", True)
        self.assertEqual((len(self.said), self.win.library_move.moving), (1, None))
        self.is_at(self.old)

    def test_what_it_says(self):
        def words(*clashes, late=False):
            dlg = library_move.ClashDialog(self.win, clashes, late)
            self.addCleanup(dlg.deleteLater)
            return dlg, "".join(dlg.words)
        file, folder = Clash("a.mp4", (2048, 0), (100, 0)), Clash("b", None, (100, 0))
        dlg, said = words(file)
        self.assertTrue(dlg.list.topLevelItem(0).text(1).startswith("2.0 KB"))
        for part in ("程式不會動新位置的這些檔案", "先自己把新位置的檔案移走，再搬一次", "會改用新位置的那一份，內容可能不同"):
            self.assertIn(part, said)
        self.assertNotIn("會找不到檔案", said)
        self.assertIn("會找不到檔案", words(file, folder)[1])
        self.assertIn("它們會留在新位置", words(file, late=True)[1])


if __name__ == "__main__":
    unittest.main()
