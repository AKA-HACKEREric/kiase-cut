"""Media that is only linked from outside the project's Media folder says 移除 (nothing on disk goes); media inside it
keeps 刪除 (to the trash); a mixed pick says 刪除 and names how many are only links."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import library, workspace  # noqa: E402
from test_workspace import png  # noqa: E402

APP = QApplication.instance() or QApplication([])


class RemoveVsDelete(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = os.path.realpath(self.tmp.name)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.proj, w.path = workspace.create(d, "P", 640, 360, 30)
        w.root = workspace.root_of(w.path)
        inside = library.import_copy(w.root, [png(d + "/src/inside.png")], library.folder_dir(w.proj, w.root, None))
        library.apply_scan(w.proj, w.root, library.scan(w.root, library.known_paths(w.proj)))
        self.outside = png(d + "/elsewhere/outside.png")
        library.add_files(w.proj, [self.outside])
        by = {os.path.basename(i["path"]): i["id"] for i in library.lib(w.proj)["items"]}
        self.inside_id, self.outside_id = by["inside.png"], by["outside.png"]
        self.inside_path = library.norm(next(iter(inside.values())))

    def close_window(self):
        self.win.dirty = False
        self.win.proj = None
        self.win.close()

    def asked(self, idents):
        got = {}

        def question(_parent, key, title, text):
            got.update(key=key, title=title, text=text)
            return False
        with mock.patch("kiasecut.ui.main_window.questions.question", question):
            self.win.delete_library(idents)
        return got

    def test_which_is_which(self):
        w = self.win
        self.assertTrue(w.library_link_only([self.outside_id]))
        self.assertFalse(w.library_link_only([self.inside_id]))
        self.assertFalse(w.library_link_only([self.inside_id, self.outside_id]))

    def test_a_link_says_remove_and_keeps_the_file(self):
        got = self.asked([self.outside_id])
        self.assertEqual((got["key"], got["title"]), ("remove_media", "移除"))
        self.assertNotIn("回收筒", got["text"])
        with mock.patch("kiasecut.ui.main_window.questions.question", lambda *a: True):
            self.win.delete_library([self.outside_id])
        self.assertTrue(os.path.exists(self.outside))
        self.assertEqual([i["id"] for i in library.lib(self.win.proj)["items"]], [self.inside_id])

    def test_a_file_in_media_says_delete(self):
        got = self.asked([self.inside_id])
        self.assertEqual((got["key"], got["title"]), ("delete_media", "刪除"))
        self.assertIn("回收筒", got["text"])

    def test_mixed_says_delete_and_counts_the_links(self):
        got = self.asked([self.inside_id, self.outside_id])
        self.assertEqual(got["key"], "delete_media")
        self.assertIn("1 個只是連到別處", got["text"])

    def test_the_menu_label(self):
        lb = self.win.library
        self.assertTrue(lb.link_only([self.outside_id]))
        self.assertFalse(lb.link_only([self.inside_id]))


class NoProjectFolderYet(unittest.TestCase):
    """A new project that is not saved has no folder: its media are all links, 移除 works (and takes only the link)."""

    def test_remove_works_before_the_first_save(self):
        from kiasecut import project
        from kiasecut.ui.main_window import MainWindow
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = MainWindow()

        def close():
            w.dirty = False
            w.proj = None
            w.close()
        self.addCleanup(close)
        w.proj, w.root, w.path = project.new(640, 360, 30), None, None
        f = png(os.path.realpath(tmp.name) + "/a/one.png")
        library.add_files(w.proj, [f])
        ident = library.lib(w.proj)["items"][0]["id"]
        self.assertTrue(w.library_link_only([ident]))
        self.assertTrue(w.library.link_only([ident]))
        got = {}

        def question(_parent, key, title, text):
            got.update(key=key, title=title)
            return True
        with mock.patch("kiasecut.ui.main_window.questions.question", question):
            w.delete_library([ident])
        self.assertEqual((got["key"], got["title"]), ("remove_media", "移除"))
        self.assertEqual(library.lib(w.proj)["items"], [])
        self.assertTrue(os.path.exists(f))


if __name__ == "__main__":
    unittest.main()
