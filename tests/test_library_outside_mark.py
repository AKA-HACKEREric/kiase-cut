"""Library items whose file is not in the project's Media folder (not copied in yet) are marked: their words in the warning colour (the picture is not touched)."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import library, project  # noqa: E402
from kiasecut.ui.library import LibraryPanel, ROLE_ID  # noqa: E402

APP = QApplication.instance() or QApplication([])


class OutsideMark(unittest.TestCase):
    def setUp(self):
        self.tmp = library.norm(tempfile.mkdtemp(prefix="outside-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp + "/Proj"
        os.makedirs(library.mroot_of(self.root), exist_ok=True)
        self.inside = library.mroot_of(self.root) + "/in.mp4"
        self.out = self.tmp + "/elsewhere.mp4"
        for p in (self.inside, self.out):
            open(p, "w").close()
        self.proj = project.new(320, 180, 30)
        lib = library.lib(self.proj)
        lib["items"] = [{"id": "i1", "name": "in", "kind": "video", "path": self.inside, "folder": None},
                        {"id": "i2", "name": "out", "kind": "video", "path": self.out, "folder": None},
                        {"id": "i3", "name": "style", "kind": "textstyle", "path": "", "folder": None}]

    def test_only_files_outside_media_are_outside(self):
        self.assertEqual(library.outside_items(self.proj, self.root), {"i2"})

    def test_the_panel_marks_them_apart(self):
        panel = LibraryPanel()
        panel.set_library(library.lib(self.proj), (), library.outside_items(self.proj, self.root))
        nodes = {panel.tree.topLevelItem(i).data(0, ROLE_ID): panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())}
        plain, marked = nodes["i1"], nodes["i2"]
        self.assertNotEqual(plain.foreground(0).color(), marked.foreground(0).color())
        self.assertEqual(plain.icon(0).pixmap(40, 24).toImage(), marked.icon(0).pixmap(40, 24).toImage())     # (the picture is left as it is)
        self.assertIn(self.out, marked.toolTip(0))
        self.assertNotIn("複製", plain.toolTip(0))


if __name__ == "__main__":
    unittest.main()
