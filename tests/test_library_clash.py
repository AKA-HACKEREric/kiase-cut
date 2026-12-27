"""The Library moved into a folder that has files of the same names (librarymove.py): they are listed before anything is written, only what
was said to be replaced is, and what turns up there meanwhile is asked about too. (The question itself: test_library_move.py.)"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests  # noqa: E402,F401
from kiasecut import library, librarymove  # noqa: E402
from kiasecut.librarymove import KEEP, REPLACE  # noqa: E402


class ClashTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = tmp.name + "/old", tmp.name + "/new"
        os.makedirs(self.old)
        os.makedirs(self.new)
        self.trashed = []
        self.move = librarymove.Move(self.old, self.new, self.trash)

    def trash(self, path):
        with open(path) as f:
            self.trashed.append(f.read())
        os.remove(path)

    def put(self, root, rel, words, time=None):
        path = f"{root}/{rel}"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(words)
        if time is not None:
            os.utime(path, (time, time))
        return path

    def files(self, root):
        out = {}
        for d, dirs, names in os.walk(root):
            for n in names:
                path = os.path.join(d, n)
                with open(path) as f:
                    out[library.slash(os.path.relpath(path, root))] = f.read()
        return out

    def rels(self, clashes):
        return [c.rel for c in clashes]

    def test_listed_and_nothing_written(self):
        self.put(self.old, "videos/a.mp4", "ours", 1_700_000_000)
        self.put(self.old, "videos/new.mp4", "only ours")
        self.put(self.old, "compounds/.media/1f/pic.png", "ours")
        self.put(self.new, "videos/a.mp4", "the one there", 1_600_000_000)
        self.put(self.new, "compounds/.media/1f/pic.png", "another")
        self.put(self.new, "videos/theirs.mp4", "only theirs")
        before = self.files(self.old), self.files(self.new)
        clashes = self.move.check()
        self.assertEqual(self.rels(clashes), ["compounds/.media/1f/pic.png", "videos/a.mp4"])
        self.assertEqual((clashes[1].ours, clashes[1].theirs), ((4, 1_700_000_000 * 10 ** 9), (13, 1_600_000_000 * 10 ** 9)))
        self.assertEqual((self.files(self.old), self.files(self.new)), before)

    def test_a_folder_that_is_not_there_yet(self):
        self.put(self.old, "videos/a.mp4", "ours")
        move = librarymove.Move(self.old, self.new + "/deep/er", self.trash)
        self.assertEqual(move.check(), [])
        self.assertFalse(os.path.exists(self.new + "/deep"))
        self.assertEqual(move.copy(), [])
        self.assertEqual(self.files(self.new + "/deep/er"), {"videos/a.mp4": "ours"})

    def test_the_same_file_needs_no_question(self):
        """Same size and time, or every byte; the same size alone is not enough."""
        self.put(self.old, "a", "same", 1000)
        self.put(self.new, "a", "same", 1001)
        self.put(self.old, "b", "same", 1000)
        self.put(self.new, "b", "same", 9000)
        self.put(self.old, "c", "ours", 1000)
        self.put(self.new, "c", "them", 9000)
        self.assertEqual(self.rels(self.move.check()), ["c"])
        self.assertEqual(self.rels(self.move.copy()), ["c"])
        self.assertEqual([os.stat(f"{self.new}/{n}").st_mtime for n in "abc"], [1001, 9000, 9000])

    def test_the_index_is_not_copied(self):
        self.put(self.old, ".index.json", "ours")
        self.put(self.new, ".index.json", "theirs")
        self.assertEqual((self.move.check(), self.move.copy()), ([], []))
        self.assertEqual(self.files(self.new), {".index.json": "theirs"})

    def test_each_as_it_was_answered(self):
        for n in "ab":
            self.put(self.old, n, "ours")
            self.put(self.new, n, "theirs " + n)
        a, b = self.move.check()
        self.move.answer([(a, REPLACE), (b, KEEP)])
        self.assertEqual(self.move.copy(), [])
        self.assertEqual(self.files(self.new), {"a": "ours", "b": "theirs b"})
        self.assertEqual(self.trashed, ["theirs a"])
        self.assertEqual(self.files(self.old), {"a": "ours", "b": "ours"})

    def test_a_file_in_the_way_of_a_folder_and_the_reverse(self):
        self.put(self.old, "videos/trip/a.mp4", "ours")
        self.put(self.old, "sounds/ding", "ours")
        self.put(self.old, "z", "ours")
        self.put(self.new, "videos/trip", "a file")
        self.put(self.new, "sounds/ding/x.wav", "in a folder")
        clashes = self.move.check()
        self.assertEqual([(c.rel, c.ours is None, c.theirs is None, c.replaceable) for c in clashes],
                         [("sounds/ding", False, True, False), ("videos/trip", True, False, False)])
        self.move.answer([(c, REPLACE) for c in clashes])                # (they stay whatever is said)
        self.assertEqual(self.move.copy(), [])
        self.assertEqual(self.files(self.new), {"videos/trip": "a file", "sounds/ding/x.wav": "in a folder", "z": "ours"})
        self.assertEqual(self.trashed, [])

    def test_one_that_comes_after_the_question(self):
        """Before its turn, and while ours is being copied: left alone, and told."""
        self.put(self.old, "a", "ours")
        self.put(self.old, "b", "ours")
        self.put(self.old, "c", "ours")
        self.assertEqual(self.move.check(), [])
        self.put(self.new, "a", "came before")
        real = library.shutil.copy2

        def meanwhile(src, dst):
            if os.path.basename(src) == "b":
                self.put(self.new, "b", "came during")
            return real(src, dst)
        with mock.patch.object(library.shutil, "copy2", meanwhile):
            late = self.move.copy()
        self.assertEqual(self.rels(late), ["a", "b"])
        self.assertEqual(self.files(self.new), {"a": "came before", "b": "came during", "c": "ours"})
        self.move.answer([(late[0], REPLACE), (late[1], KEEP)])
        self.assertEqual(self.move.copy(), [])
        self.assertEqual(self.files(self.new), {"a": "ours", "b": "came during", "c": "ours"})
        self.assertEqual(self.trashed, ["came before"])

    def test_one_that_is_another_since_it_was_answered(self):
        """取代 was said of the file in the list: not of the one that stands there now, whenever it came."""
        real = library.shutil.copy2
        for during in (False, True):
            with self.subTest(during=during):
                self.put(self.old, "a", "ours")
                self.put(self.new, "a", "the listed one")
                move = librarymove.Move(self.old, self.new, self.trash)
                move.answer([(c, REPLACE) for c in move.check()])
                change = lambda: self.put(self.new, "a", "saved again since")
                if not during:
                    change()
                with mock.patch.object(library.shutil, "copy2", lambda s, d: (during and change(), real(s, d))[1]):
                    self.assertEqual(self.rels(move.copy()), ["a"])
                self.assertEqual((self.files(self.new), self.trashed), ({"a": "saved again since"}, []))

    def test_no_trash_there(self):
        """The file is not deleted instead: the copying ends, and it stays."""
        self.put(self.old, "a", "ours")
        self.put(self.new, "a", "theirs")
        self.move.trash = mock.Mock(side_effect=OSError("no trash"))
        self.move.answer([(c, REPLACE) for c in self.move.check()])
        with self.assertRaisesRegex(OSError, "no trash"):
            self.move.copy()
        self.assertEqual(self.files(self.new), {"a": "theirs"})


if __name__ == "__main__":
    unittest.main()
