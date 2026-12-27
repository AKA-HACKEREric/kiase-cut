"""The Library moved into a folder that has files of the same names (librarymove.py): they are listed before anything is written, and
neither they nor what turns up there meanwhile are replaced. The old folder stays as it is. (The question itself: test_library_move.py.)"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests  # noqa: E402,F401
from kiasecut import library, librarymove  # noqa: E402


class ClashTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = tmp.name + "/old", tmp.name + "/new"
        os.makedirs(self.old)
        os.makedirs(self.new)
        self.move = librarymove.Move(self.old, self.new)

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
        move = librarymove.Move(self.old, self.new + "/deep/er")
        self.assertEqual(move.check(), [])
        self.assertFalse(os.path.exists(self.new + "/deep"))
        self.assertEqual(move.copy(), [])
        self.assertEqual(self.files(self.new + "/deep/er"), {"videos/a.mp4": "ours"})

    def test_the_same_content_needs_no_question(self):
        """Every byte counts: the same size and time are not enough, another time does not matter."""
        self.put(self.old, "a", "same", 1000)
        self.put(self.new, "a", "same", 9000)
        self.put(self.old, "b", "ours", 1000)
        self.put(self.new, "b", "them", 1000)
        self.assertEqual(self.rels(self.move.check()), ["b"])
        self.assertEqual(self.rels(self.move.copy()), ["b"])
        self.assertEqual(self.files(self.new), {"a": "same", "b": "them"})
        self.assertEqual(os.stat(self.new + "/a").st_mtime, 9000)

    def test_a_difference_at_the_end_of_a_big_file(self):
        big = "x" * (librarymove.CHUNK * 2)
        self.put(self.old, "a", big + "1")
        self.put(self.new, "a", big + "2")
        self.put(self.old, "b", big + "1")
        self.put(self.new, "b", big + "1")
        self.assertEqual(self.rels(self.move.check()), ["a"])

    def test_told_to_stop(self):
        self.put(self.old, "a", "ours")
        self.move.stop = True
        self.assertRaises(librarymove.Stopped, self.move.check)
        self.assertEqual(self.files(self.new), {})

    def test_the_index_is_not_copied(self):
        self.put(self.old, ".index.json", "ours")
        self.put(self.new, ".index.json", "theirs")
        self.assertEqual((self.move.check(), self.move.copy()), ([], []))
        self.assertEqual(self.files(self.new), {".index.json": "theirs"})

    def test_kept_and_the_old_folder_is_as_it_was(self):
        """What was not copied is still there, as is everything else."""
        self.put(self.old, "a", "ours")
        self.put(self.old, "deep/b", "only ours")
        self.put(self.new, "a", "theirs")
        self.move.keep(self.move.check())
        self.assertEqual(self.move.copy(), [])
        self.assertEqual(self.files(self.new), {"a": "theirs", "deep/b": "only ours"})
        self.assertEqual(self.files(self.old), {"a": "ours", "deep/b": "only ours"})

    def test_a_file_in_the_way_of_a_folder_and_the_reverse(self):
        self.put(self.old, "videos/trip/a.mp4", "ours")
        self.put(self.old, "sounds/ding", "ours")
        self.put(self.old, "z", "ours")
        self.put(self.new, "videos/trip", "a file")
        self.put(self.new, "sounds/ding/x.wav", "in a folder")
        clashes = self.move.check()
        self.assertEqual([(c.rel, c.ours is None, c.theirs is None) for c in clashes], [("sounds/ding", False, True), ("videos/trip", True, False)])
        self.move.keep(clashes)
        self.assertEqual(self.move.copy(), [])
        self.assertEqual(self.files(self.new), {"videos/trip": "a file", "sounds/ding/x.wav": "in a folder", "z": "ours"})

    def test_one_that_comes_after_the_question(self):
        """Before its turn, and while ours is being copied: left alone, and told."""
        for n in "abc":
            self.put(self.old, n, "ours")
        self.assertEqual(self.move.check(), [])
        self.put(self.new, "a", "came before")
        real = library.shutil.copy2

        def meanwhile(src, dst):
            if os.path.basename(src) == "b":
                self.put(self.new, "b", "came during")
            return real(src, dst)
        with mock.patch.object(library.shutil, "copy2", meanwhile):
            self.assertEqual(self.rels(self.move.copy()), ["a", "b"])
        self.assertEqual(self.files(self.new), {"a": "came before", "b": "came during", "c": "ours"})


if __name__ == "__main__":
    unittest.main()
