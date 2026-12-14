"""KiaseDesign without artboards: a new document (and a new page) has none - only the pasteboard, where layers can be drawn;
the user makes artboards (the artboard tool, 新增畫板 - the first one in the middle of what is seen); the last artboard can
be deleted too (the pasteboard is open then; undo brings it back); such a document is saved and opened again."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasedesign import document, kdesign, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


class NoArtboardTests(unittest.TestCase):
    def setUp(self):
        self.w = w = DesignWindow()
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(self.close)
        self.doc = w.new_document()
        shots.settle(5)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def test_a_new_document_has_no_artboard(self):
        w, s = self.w, self.w.session
        self.assertEqual(s.boards(), [])
        self.assertTrue(s.on_pasteboard())
        self.assertEqual(len(s.pages()), 1)
        w.fit_all()
        w.refresh()
        w.design.tabs.setCurrentIndex(1)
        w.refresh()
        self.assertFalse(w.design.fields["export_go"].isEnabled())
        w.design.tabs.setCurrentIndex(0)
        self.assertIsNotNone(w.add_shape("shape.rect", QRectF(10, 10, 100, 80)))          # (a layer on the pasteboard)
        kid = w.new_artboard((400, 300))
        self.assertEqual(s.boards(), [kid])
        r = w.canvas.board_rect(kid)
        self.assertTrue(w.visible_rect().intersects(r))

    def test_the_last_artboard_can_go_and_comes_back_with_undo(self):
        w, s = self.w, self.w.session
        kid = w.new_artboard((400, 300))
        s.select_artboard(kid)
        self.assertTrue(s.delete_artboard(kid))
        self.assertEqual(s.boards(), [])
        self.assertTrue(s.on_pasteboard())
        w.refresh()
        s.undo()
        self.assertEqual(s.boards(), [kid])
        a = w.new_artboard((200, 200))
        s.pick_boards([kid, a])
        w.artboard_action("delete")
        self.assertEqual(s.boards(), [])

    def test_a_new_page_is_empty_and_the_file_keeps_it(self):
        w, s = self.w, self.w.session
        s.add_page()
        self.assertEqual(len(s.pages()), 2)
        self.assertEqual(s.boards(), [])
        d = tempfile.mkdtemp(prefix="kd-empty-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        path = os.path.join(d, "e.kdesign")
        kdesign.write(path, s.root)
        doc = w.open_file(path)
        self.assertIsNotNone(doc)
        self.assertEqual(len(w.session.pages()), 2)
        self.assertEqual(document.artboard_ids(w.session.root), [])


if __name__ == "__main__":
    unittest.main()
