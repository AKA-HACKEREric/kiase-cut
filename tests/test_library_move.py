"""設定 → Library 位置: LibraryMove (ui/library_move.py) moves the Library, and asks about the
files the new folder has under the same names. (What is copied then: test_library_clash.py.)"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QSettings, QTimer  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtWidgets import QApplication, QDialogButtonBox  # noqa: E402

from kiasecut import library, project  # noqa: E402
from kiasecut.librarymove import KEEP, REPLACE, Clash  # noqa: E402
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
        self.asked, self.trashed, self.said = [], [], []
        for owner, name, new in ((library_move, "trash", self.trash), (library_move.QMessageBox, "critical", lambda _w, _t, msg: self.said.append(msg)),
                                 (library_move.QMessageBox, "warning", lambda _w, _t, msg: self.said.append(msg))):
            p = mock.patch.object(owner, name, new)
            p.start()
            self.addCleanup(p.stop)

    def trash(self, path):
        self.trashed.append(self.read(path))
        os.remove(path)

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
        """The question is answered with these, one after the other: said to all of its files (None: 取消)."""
        whats = list(whats)

        def run(dlg):
            self.assertFalse(dlg.go.isEnabled())
            self.asked.append([it.text(0) for _c, it in dlg.rows])
            what = whats.pop(0)
            if what is None:
                QTimer.singleShot(0, dlg.buttons.button(QDialogButtonBox.Cancel).click)
            else:
                dlg.say_all(what)
                QTimer.singleShot(0, dlg.go.click)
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

    def test_replaced(self):
        self.answering(REPLACE)
        self.start()
        self.assertEqual((self.asked, self.there(), self.trashed), ([["sounds/ding.wav"]], "ours", ["the one there"]))
        self.is_at(self.new)

    def test_kept_and_the_clips_use_it(self):
        p = project.new(320, 180, 10)
        library.place_item(p, {"name": "ding.wav", "path": self.old + "/sounds/ding.wav", "folder": None, "kind": "audio", "duration_us": 1_000_000}, None, 0)
        project.refresh_duration(p)
        self.win.set_project(p)
        self.answering(KEEP)
        self.start()
        self.assertEqual((self.there(), self.trashed), ("the one there", []))
        self.is_at(self.new)
        self.assertEqual([c["media"]["path"] for c in project.all_clips(self.win.proj)], [self.new + "/sounds/ding.wav"])

    def test_cancelled(self):
        self.put(self.old, "only ours", "other.wav")
        self.answering(None)
        self.start()
        self.assertEqual((self.there(), self.trashed, os.listdir(self.new + "/sounds")), ("the one there", [], ["ding.wav"]))
        self.assertEqual(os.listdir(self.new), ["sounds"])
        self.is_at(self.old)

    def test_one_that_turns_up_later(self):
        """Asked about as well; 取消 then leaves the Library where it was."""
        self.put(self.old, "ours", "late.wav")
        real = library_move.Move.copy

        def copy(move):
            if len(self.asked) == 1:
                self.put(self.new, "came later", "late.wav")
            return real(move)
        for second in (None, KEEP):
            with self.subTest(second), mock.patch.object(library_move.Move, "copy", copy):
                self.asked.clear()
                self.answering(REPLACE, second)
                self.start()
                self.assertEqual(self.asked[1:], [["sounds/late.wav"]])
                self.assertEqual((self.there(), self.there("late.wav")), ("ours", "came later"))
                self.is_at(self.new if second else self.old)
                os.remove(self.new + "/sounds/late.wav")
                self.put(self.new, "the one there")

    def test_no_trash_there(self):
        self.answering(REPLACE)
        with mock.patch.object(library_move, "trash", mock.Mock(side_effect=OSError("no trash"))):
            self.start()
        self.assertEqual((self.there(), len(self.said)), ("the one there", 1))
        self.assertIn("no trash", self.said[0])
        self.is_at(self.old)

    def test_cancelled_with_the_settings_still_open(self):
        """套用, 取消 in the question, then 確定: the dialog does not take the new folder for the Library (it would go there without copying)."""
        self.answering(None)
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

    def test_the_list(self):
        """Every file has to have its answer; a file against a folder can only stay."""
        both, folder = Clash("a.mp4", (2048, 0), (100, 0)), Clash("b", None, (100, 0))
        dlg = library_move.ClashDialog(self.win, [both, folder, Clash("c.mp4", (1, 0), (2, 0))])
        self.addCleanup(dlg.deleteLater)
        rows = [it for _c, it in dlg.rows]
        self.assertTrue(rows[0].text(1).startswith("2.0 KB"))
        dlg.say(rows[0], REPLACE)
        self.assertFalse(dlg.go.isEnabled())
        dlg.say(rows[2], KEEP)
        self.assertTrue(dlg.go.isEnabled())
        self.assertEqual([what for _c, what in dlg.answers()], [REPLACE, KEEP, KEEP])
        dlg.say_all(REPLACE)
        self.assertEqual([what for _c, what in dlg.answers()], [REPLACE, KEEP, REPLACE])
        with mock.patch.object(library_move.QMenu, "exec", autospec=True, side_effect=lambda menu, _at: menu.actions()[1].trigger()) as menu:
            dlg.list.itemClicked.emit(rows[0], 3)
            dlg.list.itemClicked.emit(rows[1], 3)                       # (nothing to choose)
            dlg.list.itemClicked.emit(rows[2], 0)                       # (another column)
        self.assertEqual((menu.call_count, dlg.answers()[0][1]), (1, KEEP))


if __name__ == "__main__":
    unittest.main()
