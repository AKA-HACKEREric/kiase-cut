"""The Library moved into a folder that has files of the same names (librarymove.py): they are listed before anything is written, and
neither they nor what turns up there meanwhile are replaced. The old folder stays as it is. (The question itself: test_library_move.py.)"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests  # noqa: E402,F401
from kiasecut import library, librarymove, userlib  # noqa: E402


def link(target, path):
    """path leads to the folder target (a junction on Windows: a symbolic link needs a right there)."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(os.path.abspath(target), os.path.abspath(path))
    else:
        os.symlink(target, path)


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

    def test_what_cut_off_copies_left_is_not_copied(self):
        """Neither the files (anywhere) nor the folders right in the Library; what only looks alike is."""
        for rel in ("videos/.kc-abcd1234.part", "compounds/.media/1f/.kc-abcd_234.part", ".kc-0123abcd.part/a.kcsfx"):
            self.put(self.old, rel, "half")
        self.put(self.old, "sounds/.kc-abcd1234.part", "half")
        self.put(self.new, "sounds/.kc-abcd1234.part", "another half")
        alike = {"videos/a.mp4.part": "1", "videos/.kc-mine.part": "2", "videos/.kc-abcd1234.part.mp4": "3", "videos/.kc-abcd1234.parts/a.mp4": "4",
                 "videos/.kc-0123abcd.part/b.mp4": "5"}
        for rel, words in alike.items():
            self.put(self.old, rel, words)
        before = self.files(self.old)
        self.assertEqual((self.rels(self.move.check()), self.rels(self.move.copy())), ([], []))
        self.assertEqual(self.files(self.new), {**alike, "sounds/.kc-abcd1234.part": "another half"})
        self.assertEqual(sorted(self.move.copied), sorted(alike))
        self.assertFalse(os.path.exists(self.new + "/.kc-0123abcd.part"))
        self.assertEqual(self.files(self.old), before)

    def test_links_in_a_folder_that_is_not_copied(self):
        """They are neither told of nor in the way."""
        part = self.old + "/.kc-0123abcd.part"
        gone = self.old + "/gone"
        for folder in (part, gone):
            os.makedirs(folder)
        link(gone, part + "/dead")
        os.rmdir(gone)
        link(part, part + "/loop")
        self.put(self.old, "a", "ours")
        self.assertEqual((self.move.check(), self.move.dead, self.move.copy()), ([], set(), []))
        self.assertEqual((self.files(self.new), self.move.left), ({"a": "ours"}, {".kc-0123abcd.part"}))

    def test_a_read_only_file_whose_place_is_taken_meanwhile(self):
        """Windows removes no read-only file: the copy, read-only as its original, must go all the same, and the file there be told of."""
        path = self.put(self.old, "a", "ours")
        os.chmod(path, 0o444)
        self.addCleanup(os.chmod, path, 0o644)
        copy, remove = library.shutil.copy2, os.remove

        def copying(src, dst):
            copy(src, dst)
            self.put(self.new, "a", "came later")

        def removing(p):
            if not os.stat(p).st_mode & 0o200:
                raise PermissionError(13, "Access is denied", p)
            remove(p)
        with mock.patch.object(library.shutil, "copy2", copying), mock.patch.object(library.os, "remove", removing):
            self.assertEqual(self.rels(self.move.copy()), ["a"])
        self.assertEqual(self.files(self.new), {"a": "came later"})
        self.assertEqual((self.files(self.old), os.stat(path).st_mode & 0o777), ({"a": "ours"}, 0o444))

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

    def refused(self, *words, old=None, new=None):
        """The Library cannot become new: said before anything is written, in either folder."""
        before = self.files(self.old), self.names()
        with self.assertRaises(librarymove.CannotMove) as got:
            librarymove.Move(old or self.old, new or self.new).check()
        for word in words:
            self.assertIn(word, str(got.exception))
        self.assertEqual((self.files(self.old), self.names()), before)

    def names(self):
        top = os.path.dirname(self.old)
        return sorted(os.path.join(d, n) for d, dirs, files in os.walk(top) for n in dirs + files)

    def test_one_inside_the_other(self):
        self.put(self.old, "videos/a.mp4", "ours")
        self.refused("裡面", new=self.old + "/videos/deep")
        self.refused("裡面", new=os.path.dirname(self.old))

    def test_a_link_into_the_library(self):
        """Copied there, the Library went into itself without end."""
        self.put(self.old, "a.mp4", "ours")
        for name in ("zz", "backup"):
            os.makedirs(f"{self.old}/{name}")
            link(f"{self.old}/{name}", f"{self.new}/{name}")
            self.refused("裡面", new=f"{self.new}/{name}")
            self.refused("裡面", new=f"{self.new}/{name}/not there yet")

    def test_a_link_to_the_library_itself(self):
        self.put(self.old, "a.mp4", "ours")
        link(self.old, self.new + "/same")
        self.refused("同一個", new=self.new + "/same")

    def test_the_library_is_a_link_into_the_new_folder(self):
        self.put(self.new, "real/a.mp4", "ours")
        link(self.new + "/real", self.old + "/lib")
        self.refused("裡面", old=self.old + "/lib")

    def test_folders_in_them_that_are_links(self):
        self.put(self.old, "videos/a.mp4", "ours")
        os.makedirs(self.old + "/videos/deep")
        link(self.old + "/videos/deep", self.new + "/videos")            # (the new one's leads into the old)
        self.refused("videos")
        os.rmdir(self.new + "/videos") if os.name == "nt" else os.unlink(self.new + "/videos")
        self.put(self.new, "outside/b.mp4", "ours too")
        link(self.new, self.old + "/sounds")                             # (the old one's holds the new)
        self.refused("sounds")

    def test_a_folder_that_leads_back_to_the_library(self):
        self.put(self.old, "videos/a.mp4", "ours")
        os.makedirs(self.old + "/images")
        link(self.old, self.old + "/images/again")
        before = self.names_flat()
        with self.assertRaises(librarymove.CannotMove) as got:
            self.move.check()
        self.assertIn("images/again", str(got.exception))
        self.assertEqual(self.names_flat(), before)

    def names_flat(self):
        return sorted(os.listdir(self.old)), sorted(os.listdir(self.new))

    def test_the_same_linked_folder_in_both(self):
        """Not in each other's way: nothing in it needs copying."""
        shared = os.path.dirname(self.old) + "/shared"
        self.put(shared, "a.mp4", "of both")
        self.put(self.old, "sounds/b.wav", "ours")
        link(shared, self.old + "/videos")
        link(shared, self.new + "/videos")
        self.assertEqual((self.move.check(), self.move.copy()), ([], []))
        self.assertEqual((os.listdir(shared), os.listdir(self.new + "/sounds")), (["a.mp4"], ["b.wav"]))

    def test_a_linked_folder_elsewhere_is_copied(self):
        elsewhere = os.path.dirname(self.old) + "/elsewhere"
        self.put(elsewhere, "deep/a.mp4", "ours")
        link(elsewhere, self.old + "/videos")
        self.assertEqual((self.move.check(), self.move.copy()), ([], []))
        self.assertEqual(self.files(self.new), {"videos/deep/a.mp4": "ours"})

    def dead(self, rel):
        """A link in the old Library to something that is gone."""
        gone = os.path.dirname(self.old) + "/gone"
        os.makedirs(gone)
        os.makedirs(os.path.dirname(f"{self.old}/{rel}"), exist_ok=True)
        link(gone, f"{self.old}/{rel}")
        os.rmdir(gone)
        self.assertTrue(os.path.lexists(f"{self.old}/{rel}") and not os.path.exists(f"{self.old}/{rel}"))

    def test_links_that_lead_nowhere(self):
        """Found before anything is copied, also in folders the new place has not got; what comes after them is copied."""
        self.dead("videos/a.mp4")
        self.dead("sounds/deep/b.wav")
        self.put(self.old, "videos/b.mp4", "ours")
        self.put(self.old, "sounds/deep/c.wav", "ours")
        self.put(self.new, "videos/a.mp4", "the one there")
        self.assertEqual(self.move.check(), [])
        self.assertEqual(sorted(self.move.dead), ["sounds/deep/b.wav", "videos/a.mp4"])
        self.assertEqual(self.files(self.new), {"videos/a.mp4": "the one there"})
        self.assertEqual(self.move.copy(), [])
        self.assertEqual(self.files(self.new), {"videos/a.mp4": "the one there", "videos/b.mp4": "ours", "sounds/deep/c.wav": "ours"})
        self.assertTrue(os.path.lexists(self.old + "/videos/a.mp4") and os.path.lexists(self.old + "/sounds/deep/b.wav"))

    def test_it_says_what_was_copied_when_it_fails(self):
        for rel in ("a/1", "b/2", "b/3", "c/4"):
            self.put(self.old, rel, "ours")
        self.put(self.new, "b/theirs", "x")
        real = library.copy_new

        def copy(src, dst):
            if src.endswith("3"):
                raise OSError(28, "No space left on device")
            return real(src, dst)
        with mock.patch.object(library, "copy_new", copy), self.assertRaises(OSError):
            self.move.copy()
        self.assertEqual((self.move.copied, self.move.made, self.move.at), (["a/1", "b/2"], ["a"], "b/3"))
        self.assertEqual(self.files(self.new), {"a/1": "ours", "b/2": "ours", "b/theirs": "x"})
        self.assertEqual(self.move.copy(), [])                           # (once more: the rest)
        self.assertEqual(self.files(self.new), {"a/1": "ours", "b/2": "ours", "b/3": "ours", "c/4": "ours", "b/theirs": "x"})

    def test_a_file_where_a_category_goes(self):
        for name in [key for key, _ in userlib.CATEGORIES] + [userlib.TRANSITIONS]:
            with self.subTest(name):
                path = self.put(self.new, name, "a file of the user's")
                self.refused(f"「{name}」")
                os.remove(path)
        self.refused("檔案", new=self.put(self.new, "file", "x"))


if __name__ == "__main__":
    unittest.main()
