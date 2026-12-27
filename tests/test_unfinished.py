"""Copies that were cut off (kiasecut/unfinished.py): found with what they were going to be, never one that is being written, and nothing removed by
looking; the button and the list of the media library (ui/unfinished_copies.py), where the user deletes the ones they pick."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kiasecut import library, onlyone, project, unfinished  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = QApplication.instance() or QApplication([])
OLD = 3600
COPY = """
import os, sys
sys.path.insert(0, {root!r})
import tests
from kiasecut import library
def half(src, dst):
    with open(src, "rb") as a, open(dst, "wb") as b:
        b.write(a.read(500))
    {then}
library.shutil.copy2 = half
{what}
"""
ENDS, WAITS = "os._exit(7)", "print('half', flush=True); sys.stdin.readline()"


class Folders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = library.norm(tmp.name)
        notes = unfinished.notes_dir()
        self.assertTrue(library.within(library.norm(notes), library.norm(os.environ["KIASECUT_TEST_HOME"])), notes)
        shutil.rmtree(notes, ignore_errors=True)
        self.src = self.dir + "/from/訪談.mp4"
        self.media = self.dir + "/Proj/Media"
        for d in (os.path.dirname(self.src), self.media):
            os.makedirs(d)
        with open(self.src, "wb") as f:
            f.write(b"x" * 1000)

    def code(self, then, what=None):
        what = what or f"library.import_copy({self.dir + '/Proj'!r}, [{self.src!r}], {self.media!r})"
        return [sys.executable, "-X", "utf8", "-c", COPY.format(root=ROOT, then=then, what=what)]

    def cut_off(self, what=None):
        """A copy whose program ends half way."""
        r = subprocess.run(self.code(ENDS, what), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 7, r.stderr[-800:])

    def part(self, folder, name=".kc-abcd1234.part", age=OLD, size=300):
        """One nothing is known of, last written age seconds ago."""
        os.makedirs(folder, exist_ok=True)
        path = library.norm(os.path.join(folder, name))
        with open(path, "wb") as f:
            f.write(b"y" * size)
        os.utime(path, (time.time() - age,) * 2)
        return path


class Finding(Folders):
    def test_what_it_was_going_to_be(self):
        store = self.dir + "/Library/compounds/.media"
        os.makedirs(store)
        for name, folder, what in (("import_copy", self.media, None),
                                   ("collect", self.media + "/a", f"library.collect({{{self.src!r}: {self.media + '/a/訪談 (2).mp4'!r}}})"),
                                   ("a hidden folder", store, f"library.copy_whole({self.src!r}, {store + '/訪談.mp4'!r})"),
                                   ("the Library moved", self.media + "/b", f"library.shutil.copytree({os.path.dirname(self.src)!r}, "
                                    f"{self.media + '/b'!r}, copy_function=library.copy_over, dirs_exist_ok=True)")):
            with self.subTest(name):
                since = time.time()
                self.cut_off(what)
                one, = [f for f in unfinished.find(self.dir) if os.path.dirname(f.path) == folder]
                self.assertEqual((one.name, library.norm(one.source), one.size), ("訪談 (2).mp4" if name == "collect" else "訪談.mp4", self.src, 500))
                self.assertTrue(since - 5 < one.at < time.time() + 5, one.at - since)

    def test_the_project_was_moved_since(self):
        self.cut_off()
        os.rename(self.dir + "/Proj", self.dir + "/Other")
        one, = unfinished.find(self.dir + "/Other")
        self.assertEqual(one.name, "訪談.mp4")

    def test_nothing_known(self):
        path = self.part(self.media)
        one, = unfinished.find(self.media)
        self.assertEqual((one.path, one.name, one.source, one.size), (path, "", "", 300))
        self.assertAlmostEqual(one.at, time.time() - OLD, delta=60)

    def test_a_note_that_cannot_be_read(self):
        self.cut_off()
        note, = [os.path.join(unfinished.notes_dir(), n) for n in os.listdir(unfinished.notes_dir())]
        for words in ("", "{", "[1]", '{"part": 3, "name": null}'):
            with self.subTest(words):
                with open(note, "w") as f:
                    f.write(words)
                part, = os.listdir(self.media)
                os.utime(os.path.join(self.media, part), (time.time() - OLD,) * 2)
                one, = unfinished.find(self.media)
                self.assertEqual((one.name, one.source), ("", ""))

    def test_other_files_are_not_listed(self):
        for name in ("a.part", ".kc-.part", ".kc-notes of mine.part", ".kc-abcd1234.part.mp4", "x.kc-abcd1234.part", ".kc-ABCD1234.part"):
            self.part(self.media, name)
        os.makedirs(self.media + "/.kc-efgh5678.part")
        self.assertEqual(unfinished.find(self.media), [])
        self.assertEqual(unfinished.find(self.dir + "/nowhere"), [])

    def test_looking_removes_nothing(self):
        self.cut_off()
        self.part(self.media)
        there = sorted(os.listdir(self.media))
        for _ in range(2):
            self.assertEqual(len(unfinished.find(self.media)), 2)
            unfinished.tidy()
        self.assertEqual(sorted(os.listdir(self.media)), there)
        self.assertTrue(any(f.name for f in unfinished.find(self.media)))


class BeingWritten(Folders):
    def test_by_this_program(self):
        seen = []

        def copying(src, dst):
            with open(dst, "wb") as f:
                f.write(b"half")
            os.utime(dst, (time.time() - OLD,) * 2)
            seen.append(unfinished.find(self.media))
        with mock.patch.object(library.shutil, "copy2", copying):
            library.copy_whole(self.src, self.media + "/a.mp4")
            library.copy_over(self.src, self.media + "/a.mp4")
        self.assertEqual(seen, [[], []])
        self.assertEqual(os.listdir(unfinished.notes_dir()), [])

    def test_by_another_program_until_it_is_ended(self):
        p = subprocess.Popen(self.code(WAITS), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(), "half")
            part, = os.listdir(self.media)
            os.utime(os.path.join(self.media, part), (time.time() - OLD,) * 2)
            self.assertEqual(unfinished.find(self.media), [])
        finally:
            p.kill()
            p.communicate(timeout=30)
        self.assertEqual([f.name for f in unfinished.find(self.media)], ["訪談.mp4"])

    def test_one_nothing_is_known_of_that_was_just_written_to(self):
        """(a program from before the notes, or on another computer)"""
        self.part(self.media, age=5)
        self.assertEqual(unfinished.find(self.media), [])

    def test_still_the_same(self):
        path = self.part(self.media)
        one, = unfinished.find(self.media)
        self.assertTrue(unfinished.unchanged(one))
        with open(path, "ab") as f:
            f.write(b"more")
        os.utime(path, (time.time() - OLD,) * 2)
        self.assertFalse(unfinished.unchanged(one))
        os.remove(path)
        self.assertFalse(unfinished.unchanged(one))


class Notes(Folders):
    def test_none_is_left_of_a_copy_that_is_done_or_failed(self):
        library.copy_whole(self.src, self.media + "/a.mp4")
        with mock.patch.object(library.shutil, "copy2", side_effect=OSError(28, "full")), self.assertRaises(OSError):
            library.copy_whole(self.src, self.media + "/b.mp4")
        self.assertEqual((os.listdir(self.media), os.listdir(unfinished.notes_dir())), (["a.mp4"], []))

    def test_a_copy_goes_on_without_one(self):
        with mock.patch.object(onlyone, "claim", side_effect=PermissionError("no")):
            library.copy_whole(self.src, self.media + "/a.mp4")
        self.assertEqual(os.listdir(self.media), ["a.mp4"])

    def test_tidy(self):
        """The note goes with its file - not when the folder is away (a drive that is not plugged in), nor one in use."""
        self.cut_off()
        note, = os.listdir(unfinished.notes_dir())
        os.rename(self.media, self.media + "2")
        unfinished.tidy()
        self.assertEqual(os.listdir(unfinished.notes_dir()), [note])
        os.rename(self.media + "2", self.media)
        os.remove(os.path.join(self.media, os.listdir(self.media)[0]))
        with onlyone.claim(os.path.join(unfinished.notes_dir(), note)):
            unfinished.tidy()
            self.assertEqual(os.listdir(unfinished.notes_dir()), [note])
        unfinished.tidy()
        self.assertEqual(os.listdir(unfinished.notes_dir()), [])


def run_until(cond, seconds=15.0):
    loop, end = QEventLoop(), time.monotonic() + seconds

    def tick():
        loop.quit() if cond() or time.monotonic() > end else QTimer.singleShot(30, tick)
    QTimer.singleShot(0, tick)
    loop.exec()
    return cond()


class InTheMediaLibrary(Folders):
    def setUp(self):
        super().setUp()
        from kiasecut.ui.main_window import MainWindow
        for name, value in (("app_root", lambda _s: self.dir), ("default_library_root", lambda _s: self.dir + "/Library"),
                            ("show_project_manager", lambda _s, *a, **k: None)):
            p = mock.patch.object(MainWindow, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.win = MainWindow()
        self.addCleanup(self.win.close)
        self.addCleanup(setattr, self.win, "dirty", False)
        self.control = self.win.unfinished
        self.project, self.mine = self.control.places["project"], self.control.places["mine"]
        self.trashed = []
        self.win.trash = lambda path: (self.trashed.append(path), os.remove(path))

    def open(self, root=None):
        root = root or self.dir + "/Proj"
        self.win.path = root + "/p.kcp"
        self.win.set_project(project.new(320, 180, 30))

    def looked(self):
        self.control.soon()
        self.assertTrue(run_until(lambda: not self.control.busy and not self.control.timer.isActive()))

    def test_no_button_without_such_files(self):
        self.open()
        self.looked()
        self.assertTrue(self.project.button.isHidden() and self.mine.button.isHidden())

    def test_each_page_has_its_own(self):
        self.cut_off()
        a, b = self.part(self.dir + "/Library/videos"), self.part(self.dir + "/Library/compounds/.media", ".kc-bbbb1234.part")
        self.open()
        self.looked()
        self.assertEqual([f.name for f in self.project.files], ["訪談.mp4"])
        self.assertEqual({f.path for f in self.mine.files}, {a, b})
        self.assertFalse(self.project.button.isHidden() or self.mine.button.isHidden())
        self.assertIn("2", self.mine.button.text())
        self.assertTrue(self.win.library.isAncestorOf(self.project.button))
        self.assertTrue(self.win.mine_pages["library"].isAncestorOf(self.mine.button))

    def test_they_go_with_the_project(self):
        self.cut_off()
        self.open()
        self.looked()
        self.assertFalse(self.project.button.isHidden())
        os.makedirs(self.dir + "/Next/Media")
        self.open(self.dir + "/Next")
        self.assertTrue(self.project.button.isHidden())
        self.assertEqual(self.project.files, [])

    def dialog(self):
        from kiasecut.ui.unfinished_copies import UnfinishedDialog
        self.cut_off()
        self.other = self.part(self.media + "/x")
        self.open()
        self.looked()
        d = UnfinishedDialog(self.control, self.project)
        self.addCleanup(d.deleteLater)
        return d

    def answer(self, button):
        self.asked = []
        return mock.patch.object(QMessageBox, "exec", lambda box: (self.asked.append(box.text()), button)[1])

    def test_only_those_picked_are_deleted_and_only_after_a_yes(self):
        d = self.dialog()
        rows = {r.file.name: r for r in d.rows}
        self.assertEqual(set(rows), {"訪談.mp4", ""})
        self.assertFalse(any(r.box.isChecked() for r in d.rows) or d.delete.isEnabled())
        rows["訪談.mp4"].box.setChecked(True)
        path = rows["訪談.mp4"].file.path
        with self.answer(QMessageBox.No):
            d.delete.click()
        self.assertEqual((self.trashed, os.path.exists(path)), ([], True))
        self.assertIn("訪談.mp4", self.asked[0])
        self.assertNotIn(os.path.basename(self.other), self.asked[0])
        with self.answer(QMessageBox.Yes):
            d.delete.click()
        self.assertEqual([library.norm(p) for p in self.trashed], [path])
        self.assertEqual([r.file.path for r in d.rows], [self.other])
        self.assertEqual([f.path for f in self.project.files], [self.other])

    def test_one_written_to_since_is_left(self):
        d = self.dialog()
        for r in d.rows:
            r.box.setChecked(r.file.path == self.other)
        with open(self.other, "ab") as f:
            f.write(b"more")
        with self.answer(QMessageBox.Yes):
            d.delete.click()
        self.assertIn(os.path.basename(self.other), self.asked[0])
        self.assertEqual(self.trashed, [])
        self.assertTrue(os.path.exists(self.other))
        self.assertEqual(len(self.asked), 2)                   # (the question, and what was left)

    def test_one_that_cannot_be_deleted(self):
        d = self.dialog()
        for r in d.rows:
            r.box.setChecked(True)

        def trash(path):
            if path == self.other:
                raise OSError("in use")
            os.remove(path)
        self.win.trash = trash
        with self.answer(QMessageBox.Yes):
            d.delete.click()
        self.assertEqual([r.file.path for r in d.rows], [self.other])
        self.assertIn("in use", self.asked[-1])

    def test_show_in_the_file_manager(self):
        d = self.dialog()
        shown = []
        self.win.reveal_path = lambda path, select=True: shown.append((path, select))
        row = next(r for r in d.rows if r.file.path == self.other)
        row.reveal.click()
        self.assertEqual(shown, [(self.other, True)])


if __name__ == "__main__":
    unittest.main()
