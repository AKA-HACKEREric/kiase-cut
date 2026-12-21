"""The long lists (a text clip's fonts, a text node's, a 字體 node's; the groups side by side of 混合模式, a filter's, a node's grouped menu;
an image / video / compound mask's pictures): ↑ ↓ in its search box step through the fonts (not the timeline's 剪輯點 keys) and the text shows each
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

from kiasecut import edit, library, menugroups, project, workspace  # noqa: E402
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
        if box.count() < 6:
            self.skipTest("too few fonts on this machine")
        box.setProperty("kcBigAlways", True)            # (the searchable list however few fonts the machine has: a CI one has few)
        QTest.mouseMove(box)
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
        """The mouse onto row n of the open list (rests there). The list opens scrolled to the clip's font, which on another machine
        (another default font, more fonts) can be far down: row n is scrolled into view first, as a hand would with the wheel."""
        lst = box.popup.list
        lst.scrollToItem(lst.item(n))
        wait(0.05)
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

    def test_keys_lead_over_a_resting_mouse(self):
        """The mouse rests on the list and Page Down scrolls other rows under it: the row the keys went to stays the one shown."""
        box, field = self.open_list()
        if box.count() < 30:
            self.skipTest("the list must scroll a page under the mouse: too few fonts on this machine")
        self.hover(box, 2)
        QTest.keyClick(field, Qt.Key_PageDown)
        wait(0.3)
        pop = box.popup
        self.assertEqual(pop.list.currentRow(), 2 + 13)
        self.assertEqual(self.shown(), box.itemData(pop.rows[15]))
        QTest.keyClick(field, Qt.Key_Escape)
        wait(0.3)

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



class GroupMenuPreview(unittest.TestCase):
    """The groups side by side (GroupMenu): the choice the mouse rests on is shown, Esc / a click elsewhere puts it back, a click
    chooses it - the clip's 混合模式, a Mix filter's 混合模式 in the effects panel, a Mix node's in the node editor."""

    def setUp(self):
        from kiasecut import fx
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="groupprev-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        c = edit.add_text(p, 0, "hello")
        cid = c["id"] if isinstance(c, dict) else c
        self.mix = edit.add_effect(p, cid, "builtin:nodes/mix")["id"]
        self.graph = edit.add_effect(p, cid, fx.GRAPH)["id"]
        self.mix_node = edit.add_graph_node(p, cid, self.graph, {"type": "filter", "ref": "builtin:nodes/mix"}, 0, 200)
        edit._graph(edit.find(p, cid)[1], self.graph)[1]["nodes"][self.mix_node]["collapsed"] = False     # (new nodes start folded)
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

    close_window = FontListPreview.close_window

    def held(self, group, key):
        """(what the project has, what the preview draws with)."""
        c = edit.find(self.win.container(), self.cid)[1]
        shown = self.win.sync.holds.clip(c, self.win.clip_time(self.cid))
        if group == "clip":
            return c.get(key), shown.get(key)
        return edit.holder(c, group).get(key), edit.holder(shown, group).get(key)

    def rest_on(self, menu, n):
        """The mouse onto the n-th choice (across the columns); its text."""
        items = [(lst, lst.item(i)) for lst in menu.lists for i in range(lst.count())]
        lst, item = items[n]
        QTest.mouseMove(lst.viewport(), lst.visualItemRect(item).center())
        wait(0.3)
        return lst, item

    def check(self, open_menu, group, key):
        before, undo = self.held(group, key)[0], len(self.win.history.undo_stack)
        menu = open_menu()
        self.rest_on(menu, 2)
        self.rest_on(menu, 4)
        have, shown = self.held(group, key)
        self.assertEqual(have, before, "only shown, not an edit yet")
        self.assertNotEqual(shown, before, "the choice the mouse rests on is shown")
        QTest.keyClick(QApplication.focusWidget() or self.win, Qt.Key_Escape)
        wait(0.3)
        self.assertEqual(self.held(group, key), (before, before))
        self.assertEqual(len(self.win.history.undo_stack), undo)
        menu = open_menu()
        lst, item = self.rest_on(menu, 5)
        shown = self.held(group, key)[1]
        QTest.mouseClick(lst.viewport(), Qt.LeftButton, pos=lst.visualItemRect(item).center())
        wait(0.6)
        self.assertEqual(self.held(group, key), (shown, shown))
        self.assertEqual(len(self.win.history.undo_stack), undo + 1)

    def open_combo(self, box):
        def go():
            QTest.mouseMove(box)
            QTest.mouseClick(box, Qt.LeftButton)
            wait(0.1)
            return box.popup
        return go

    def test_clip_blend(self):
        self.check(self.open_combo(self.win.inspector.widgets["blend"]), "clip", "blend")

    def test_filter_menu_in_the_effects_panel(self):
        w = self.win.effects.widgets
        group, key = next(k for k, box in w.items() if len(k) == 2 and k[0] == f"fx:{self.mix}" and box.property("kcGroups"))
        self.win.effects.show()
        box = w[(group, key)]
        box.window().activateWindow()
        wait(0.1)
        self.check(self.open_combo(box), group, key)

    def test_node_menu(self):
        self.win.open_node_editor(self.graph)
        wait(0.5)
        nd = self.win.nodes
        item = nd.view.items_by_id[self.mix_node]
        row = next(r for r in item.rows if getattr(r.get("p"), "type", None) == "menu" and menugroups.of(r["p"].items))   # (混合模式)
        key = nd.field_key(self.mix_node, row["p"])

        def go():
            nd.field_clicked(item, row, 0, item.mapToScene(0, 0).toPoint())
            wait(0.1)
            return nd.group_menu
        self.check(go, f"fx:{self.graph}", key)



class MaskMediaPreview(unittest.TestCase):
    """An image / video / compound mask's list (opened as the searchable list however short): the mouse resting on a picture, or the keys
    stepping to it, shows the mask cut with it; Esc puts the one before back, a click / Enter chooses (one undo step)."""

    def setUp(self):
        import subprocess
        from PIL import Image
        from kiasecut.build import find_ffmpeg
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="maskprev-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        pics, vids = [], []
        for i, size in enumerate(((64, 32), (32, 64), (48, 48))):
            path = f"{self.tmp}/pic{i}.png"
            Image.new("RGBA", size, (255, 255, 255, 255 if i % 2 else 128)).save(path)
            pics.append(path)
        for i, size in enumerate(("64x32", "32x64")):
            path = f"{self.tmp}/vid{i}.mp4"
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=10:duration=1",
                            "-pix_fmt", "yuv420p", path], check=True)
            vids.append(path)
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        library.add_files(p, pics + vids)
        a = edit.add_text(p, 0, "image")
        b = edit.add_text(p, 0, "video")
        k = edit.add_text(p, 0, "compound")
        self.comp_clip = k["id"] if isinstance(k, dict) else k
        wide, tall = edit.add_compound(p, size=(640, 160)), edit.add_compound(p, size=(160, 640))
        edit.set_mask(p, self.comp_clip, "compound")
        edit.set_mask_compound(p, self.comp_clip, wide, p["compounds"][wide])
        self.assertNotEqual(wide, tall)
        self.img_clip = a["id"] if isinstance(a, dict) else a
        self.vid_clip = b["id"] if isinstance(b, dict) else b
        edit.set_mask(p, self.img_clip, "image")
        edit.set_mask_image(p, self.img_clip, pics[0], 64, 32)
        edit.set_mask(p, self.vid_clip, "video")
        edit.set_mask_video(p, self.vid_clip, vids[0], 64, 32, 1_000_000)
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1400, 900)
        w.show()
        w.activateWindow()
        self.assertTrue(w.open_path(self.file))
        wait()

    close_window = FontListPreview.close_window

    def held(self, cid, key):
        """(what the project has, what the preview draws with) of the clip's mask."""
        c = edit.find(self.win.container(), cid)[1]
        return c["mask"].get(key), self.win.sync.holds.clip(c, self.win.clip_time(cid))["mask"].get(key)

    def check(self, cid, widget, key):
        w = self.win
        w.timeline.set_selection({cid}, cid)
        wait()
        box = None
        before, undo = self.held(cid, key)[0], len(w.history.undo_stack)

        def open_list():
            nonlocal box
            box = w.mask_panel.widgets[widget]                 # (Esc puts the clip back: the panel may have built its fields anew)
            QTest.mouseMove(box)                               # (the mouse goes to the box to click it, as a hand's does)
            QTest.mouseClick(box, Qt.LeftButton)
            wait(0.1)
            self.assertIsNotNone(getattr(box, "popup", None), "a short list opens as the searchable one too")
            return box.popup

        pop = open_list()                                      # the mouse rests on another picture: shown, not chosen
        n = next(r for r in range(pop.list.count()) if box.itemData(pop.rows[r]) not in ("", before))
        QTest.mouseMove(pop.list.viewport(), pop.list.visualItemRect(pop.list.item(n)).center())
        wait(0.3)
        other = box.itemData(pop.rows[n])
        self.assertEqual(self.held(cid, key), (before, other))
        self.assertNotEqual(self.held(cid, "w")[1] / self.held(cid, "h")[1], self.held(cid, "w")[0] / self.held(cid, "h")[0],
                            "the mask takes the shown picture's proportions")
        QTest.keyClick(QApplication.focusWidget(), Qt.Key_Escape)
        wait(0.3)
        self.assertEqual(self.held(cid, key), (before, before))
        self.assertEqual(self.held(cid, "w")[0], self.held(cid, "w")[1])
        self.assertEqual(len(w.history.undo_stack), undo)
        pop = open_list()                                      # the keys step to it, Enter chooses it
        box_field = QApplication.focusWidget()
        while box.itemData(pop.rows[pop.list.currentRow()]) != other:
            QTest.keyClick(box_field, Qt.Key_Down)
        wait(0.1)
        self.assertEqual(self.held(cid, key), (before, other))
        QTest.keyClick(box_field, Qt.Key_Return)
        wait(0.6)
        self.assertEqual(self.held(cid, key), (other, other))
        self.assertEqual(self.held(cid, "w")[0], self.held(cid, "w")[1])
        self.assertEqual(len(w.history.undo_stack), undo + 1)
        self.assertFalse(any(k[0] == cid for k in w.sync.holds.values), "nothing of it is held after the choice")

    def test_image_mask(self):
        self.check(self.img_clip, "mask_image", "image")

    def test_video_mask(self):
        self.check(self.vid_clip, "mask_video", "video")

    def test_compound_mask(self):
        self.check(self.comp_clip, "mask_compound", "compound_id")


if __name__ == "__main__":
    unittest.main()
