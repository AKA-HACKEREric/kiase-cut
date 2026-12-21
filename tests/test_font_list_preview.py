"""The font list of a text clip (and of a text node, a 字體 node in the node editor): ↑ ↓ in its search box step through the fonts (not the timeline's 剪輯點 keys) and the text shows each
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

    def hover(self, box, n):
        """The mouse onto row n of the open list (rests there)."""
        lst = box.popup.list
        QTest.mouseMove(lst.viewport(), lst.visualItemRect(lst.item(n)).center())
        wait(0.3)
        return box.itemData(box.popup.rows[n])

    def test_hover_previews_esc_puts_back(self):
        before, undo = self.font(), len(self.win.history.undo_stack)
        box, field = self.open_list()
        self.hover(box, 3)
        rested = self.hover(box, 5)
        self.assertEqual(self.shown(), rested)
        self.assertEqual(self.font(), before)
        QTest.keyClick(field, Qt.Key_Escape)
        wait(0.3)
        self.assertEqual((self.font(), self.shown()), (before, before))
        self.assertEqual(len(self.win.history.undo_stack), undo)

    def test_hover_then_click_chooses(self):
        undo = len(self.win.history.undo_stack)
        box, _field = self.open_list()
        rested = self.hover(box, 4)
        lst = box.popup.list
        QTest.mouseClick(lst.viewport(), Qt.LeftButton, pos=lst.visualItemRect(lst.item(4)).center())
        wait(0.6)
        self.assertEqual((self.font(), self.shown()), (rested, rested))
        self.assertEqual(len(self.win.history.undo_stack), undo + 1)


class NodeFontListPreview(unittest.TestCase):
    """The same in the node editor: a text node's font, a 字體 node's font."""

    def setUp(self):
        from kiasecut import fx
        from kiasecut.nodegraph import FONT
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="nodefontprev-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        c = edit.add_text(p, 0, "hello")
        cid = c["id"] if isinstance(c, dict) else c
        e = edit.add_effect(p, cid, fx.GRAPH)
        self.eid = e["id"]
        self.text = edit.add_graph_node(p, cid, self.eid, {"type": "source", "kind": "text"}, 0, 200)
        self.font_node = edit.add_graph_node(p, cid, self.eid, {"type": FONT}, 0, 400)
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1400, 900)
        w.show()
        w.activateWindow()
        self.assertTrue(w.open_path(self.file))
        wait()
        self.cid = cid
        w.timeline.set_selection({cid}, cid)
        wait()
        w.open_node_editor(self.eid)
        wait(0.5)

    close_window = FontListPreview.close_window

    def held(self, group, key):
        """(what the project has, what the preview draws with) of the clip's group key."""
        c = edit.find(self.win.container(), self.cid)[1]
        shown = edit.holder(self.win.sync.holds.clip(c, self.win.clip_time(self.cid)), group).get(key)
        return edit.holder(c, group).get(key), shown

    def run_list(self, nid, kind, group, key, end):
        nd = self.win.nodes
        item = nd.view.items_by_id[nid]
        row = next(r for r in item.rows if r["kind"] == kind)
        before = self.held(group, key)[0]
        undo = len(self.win.history.undo_stack)
        nd.field_clicked(item, row, 0, item.mapToScene(0, 0).toPoint())
        wait(0.1)
        field = QApplication.focusWidget()
        QTest.keyClick(field, Qt.Key_Down)
        QTest.keyClick(field, Qt.Key_Down)
        wait(0.1)
        have, shown = self.held(group, key)
        self.assertEqual(have, before, "only shown, not an edit yet")
        self.assertNotEqual(shown, before, "the font stepped to is shown")
        QTest.keyClick(field, end)
        wait(0.6)
        return before, shown, undo

    def check(self, nid, kind, group, key):
        before, _shown, undo = self.run_list(nid, kind, group, key, Qt.Key_Escape)
        self.assertEqual(self.held(group, key), (before, before))
        self.assertEqual(len(self.win.history.undo_stack), undo)
        before, shown, undo = self.run_list(nid, kind, group, key, Qt.Key_Return)
        self.assertEqual(self.held(group, key), (shown, shown))
        self.assertEqual(len(self.win.history.undo_stack), undo + 1)

    def test_text_node_font(self):
        self.check(self.text, "font", f"fxsrc:{self.eid}:{self.text}", "font_path")

    def test_font_node(self):
        self.check(self.font_node, "fontvalue", f"fxnode:{self.eid}:{self.font_node}", "value")


if __name__ == "__main__":
    unittest.main()
