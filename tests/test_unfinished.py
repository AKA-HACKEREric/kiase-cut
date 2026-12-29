"""Copies that were cut off (kiasecut/unfinished.py): found with what they were going to be, never one that is being written, and nothing removed by
looking; the button and the list of the media library (ui/unfinished_copies.py), which only shows them."""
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
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from kiasecut import library, onlyone, project, unfinished  # noqa: E402
from kiasecut.ui import unfinished_copies  # noqa: E402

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
                                   ("the Library moved", self.media + "/b", "from kiasecut import librarymove; "
                                    f"librarymove.Move({os.path.dirname(self.src)!r}, {self.media + '/b'!r}).copy()")):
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
        """Somebody else's .part files, and what only looks alike."""
        for name in ("a.part", "訪談.mp4.part", ".part", ".訪談.part", "kc-abcd1234.part", ".kc-.part", ".kc-notes of mine.part", ".kc-abcd1234.part.mp4", "x.kc-abcd1234.part", ".kc-ABCD1234.part"):
            self.part(self.media, name)
        os.makedirs(self.media + "/.kc-efgh5678.part")
        self.assertEqual(unfinished.find(self.media), [])
        self.assertEqual(unfinished.find(self.dir + "/nowhere"), [])

    def old_presets(self):
        lib = self.dir + "/Library"
        os.makedirs(lib + "/presets/.sound")
        for name in ("a", "b"):
            with open(f"{lib}/presets/.sound/{name}.kcsfx", "wb") as f:
                f.write(b"z" * 1000)
        return lib

    def test_the_folder_of_sound_presets_being_brought_over(self):
        """userlib.bring_sound_presets cut off: its folder, right in the Library, is listed there - with what it was going to be."""
        lib = self.old_presets()
        what = ("from kiasecut import userlib; tree = library.shutil.copytree; "
                f"library.shutil.copytree = lambda a, b, **k: tree(a, b, copy_function=half, **k); userlib.bring_sound_presets({lib!r})")
        self.cut_off(what)
        one, = unfinished.find(lib, library=True)
        self.assertEqual((os.path.dirname(one.path), one.name, library.norm(one.source), one.size), (lib, "soundpresets", lib + "/presets/.sound", 500))
        self.assertEqual(unfinished.find(lib), [])
        unfinished.tidy()                                    # (its note stays as long as it is there)
        self.assertEqual([f.name for f in unfinished.find(lib, library=True)], ["soundpresets"])

    def test_such_a_folder_of_an_older_version(self):
        lib = self.old_presets()
        path = self.dir + "/Library/.kc-0123abcd.part"
        self.part(path, "a.kcsfx")
        theirs = lib + "/videos/.kc-0123abcd.part"           # (none is made there: the user's)
        os.makedirs(theirs)
        os.utime(theirs, (time.time() - OLD,) * 2)
        self.assertEqual(unfinished.find(lib, library=True), [])        # (just made)
        os.utime(path, (time.time() - OLD,) * 2)
        self.assertEqual([(f.path, f.name, f.size) for f in unfinished.find(lib, library=True)], [(path, "", 300)])

    def test_sound_presets_while_they_are_brought_over(self):
        from kiasecut import userlib
        lib, seen, tree = self.old_presets(), [], shutil.copytree

        def copying(src, dst, **k):
            tree(src, dst, **k)
            os.utime(dst, (time.time() - OLD,) * 2)
            seen.append(unfinished.find(lib, library=True))
        with mock.patch("shutil.copytree", copying):
            self.assertTrue(userlib.bring_sound_presets(lib))
        self.assertEqual((seen, os.listdir(unfinished.notes_dir())), ([[]], []))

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
            library.copy_new(self.src, self.media + "/b.mp4")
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
        self.ready = None                                    # (the dialog of row())
        self.project, self.mine = self.control.places["project"], self.control.places["mine"]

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

    def test_and_no_room_taken(self):
        for page, button in ((self.win.library, self.project.button), (self.win.mine_pages["library"], self.mine.button)):
            lay = page.layout()
            with_it = lay.sizeHint().height()
            at = next(i for i in range(lay.count()) if lay.itemAt(i).widget() is button
                      or lay.itemAt(i).layout() is not None and lay.itemAt(i).layout().indexOf(button) >= 0)
            lay.takeAt(at)
            lay.invalidate()
            self.assertEqual(lay.sizeHint().height(), with_it)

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

    def test_a_folder_that_was_left_in_the_library(self):
        path = self.dir + "/Library/.kc-0123abcd.part"
        self.part(path, "a.kcsfx")
        os.utime(path, (time.time() - OLD,) * 2)
        self.open()
        self.looked()
        self.assertEqual([f.path for f in self.mine.files], [path])
        self.assertFalse(self.mine.button.isHidden())
        d = unfinished_copies.UnfinishedDialog(self.control, self.mine)
        self.addCleanup(d.deleteLater)
        self.assertEqual([r.where.text() for r in d.rows], ["Library/.kc-0123abcd.part"])
        self.assertEqual(os.listdir(path), ["a.kcsfx"])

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
        self.cut_off()
        self.other = self.part(self.media + "/x")
        self.open()
        self.looked()
        d = unfinished_copies.UnfinishedDialog(self.control, self.project)
        self.addCleanup(d.deleteLater)
        return d

    def test_the_list_only_shows_them(self):
        d = self.dialog()
        there = sorted(os.listdir(self.media))
        self.assertIn("Media/x/.kc-abcd1234.part", [r.where.text() for r in d.rows])
        self.assertEqual({r.file.name for r in d.rows}, {"訪談.mp4", ""})
        self.assertEqual({r.where.text() for r in d.rows}, {"Media/" + os.path.relpath(r.file.path, self.media).replace("\\", "/") for r in d.rows})
        for b in d.findChildren(QPushButton):
            self.assertIn(b.text(), ("在檔案總管中顯示", "複製路徑", "關閉"))
        self.assertEqual(sorted(os.listdir(self.media)), there)

    def test_one_the_user_took_away_meanwhile(self):
        d = self.dialog()
        os.remove(self.other)
        d.refresh()
        self.assertEqual([r.file.name for r in d.rows], ["訪談.mp4"])
        self.assertIn("1", self.project.button.text())
        os.remove(d.rows[0].file.path)
        with mock.patch.object(unfinished_copies.UnfinishedDialog, "exec") as shown:
            self.project.button.click()
        self.assertFalse(shown.called)
        self.assertTrue(self.project.button.isHidden())

    def row(self, platform):
        p = mock.patch.object(unfinished_copies, "PLATFORM", platform)
        p.start()
        self.addCleanup(p.stop)
        if self.ready is None:
            self.ready = self.dialog()
        d = self.ready
        row = unfinished_copies.Row(d, next(f for f in self.project.files if f.path == self.other))
        self.addCleanup(row.deleteLater)
        return row

    def path_can_be_copied(self, row):
        self.assertTrue(row.reveal.isHidden() and row.where.isHidden())
        self.assertFalse(row.copy.isHidden() or row.path.isHidden())
        self.assertEqual(row.path.text(), self.other)
        QGuiApplication.clipboard().clear()
        row.copy.click()
        self.assertEqual(QGuiApplication.clipboard().text(), self.other)

    def test_shown_in_windows(self):
        shown = []
        self.win.reveal_path = lambda path, select=True: shown.append((path, select))
        row = self.row("win32")
        row.reveal.click()
        self.assertEqual(shown, [(self.other, True)])
        self.assertFalse(row.reveal.isHidden() or row.where.isHidden())
        self.assertTrue(row.copy.isHidden() and row.path.isHidden())

    def test_shown_in_linux(self):
        """Its folder is opened; when nothing takes that, there is the path."""
        opened = []
        for taken in (True, False):
            with mock.patch.object(unfinished_copies.QDesktopServices, "openUrl", lambda url: (opened.append(url.toLocalFile()), taken)[1]):
                row = self.row("linux")
                row.reveal.click()
            self.assertEqual(row.reveal.isHidden(), not taken)
        self.assertEqual(opened, [os.path.dirname(self.other)] * 2)
        self.path_can_be_copied(row)

    def test_android_has_the_path(self):
        self.path_can_be_copied(self.row("android"))


if __name__ == "__main__":
    unittest.main()
