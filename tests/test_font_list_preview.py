"""The font list of a text clip: ↑ ↓ in its search box step through the fonts (not the timeline's 剪輯點 keys) and the text shows each
at once; Esc puts the font back with no edit made, Enter makes the shown one the font (one undo step)."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, library, project, workspace  # noqa: E402
from kiasecut.ui import look  # noqa: E402

APP = QApplication.instance() or QApplication([])
look.apply(APP)                                  # (its style hands long combo boxes the searchable list: bigcombo)


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class FontListPreview(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="fontprev-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        edit.add_text(p, 0, "hello")
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1400, 900)
        w.show()
        w.activateWindow()
        self.assertTrue(w.open_path(self.file))
        wait()
        self.cid = next(c["id"] for t in w.proj["tracks"] for c in t["clips"])
        w.timeline.set_selection({self.cid}, self.cid)
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def font(self):
        return edit.find(self.win.proj, self.cid)[1]["text"].get("font_path")

    def shown(self):
        """The font the preview draws the clip with now."""
        c = edit.find(self.win.container(), self.cid)[1]
        return self.win.sync.holds.clip(c, self.win.clip_time(self.cid))["text"].get("font_path")

    def open_list(self):
        box = self.win.inspector.widgets["font"]
        self.assertGreater(box.count(), 24, "needs the long list")
        QTest.mouseClick(box, Qt.LeftButton)
        wait(0.1)
        field = QApplication.focusWidget()
        self.assertIsNotNone(field)
        return box, field

    def test_arrows_preview_esc_puts_back(self):
        before, playhead, undo = self.font(), self.win.playhead_us(), len(self.win.history.undo_stack)
        box, field = self.open_list()
        QTest.keyClick(field, Qt.Key_Down)
        QTest.keyClick(field, Qt.Key_Down)
        wait(0.1)
        self.assertEqual(self.win.playhead_us(), playhead, "↓ moved the playhead: the timeline took it")
        self.assertNotEqual(self.shown(), before)
        self.assertEqual(self.font(), before, "only shown, not an edit yet")
        QTest.keyClick(field, Qt.Key_Escape)
        wait(0.3)
        self.assertEqual(self.shown(), before)
        self.assertEqual(self.font(), before)
        self.assertEqual(len(self.win.history.undo_stack), undo)

    def test_enter_chooses_shown(self):
        before, undo = self.font(), len(self.win.history.undo_stack)
        box, field = self.open_list()
        QTest.keyClick(field, Qt.Key_Down)
        wait(0.1)
        seen = self.shown()
        QTest.keyClick(field, Qt.Key_Return)
        wait(0.6)
        self.assertNotEqual(self.font(), before)
        self.assertEqual(self.font(), seen)
        self.assertEqual(len(self.win.history.undo_stack), undo + 1)


if __name__ == "__main__":
    unittest.main()
