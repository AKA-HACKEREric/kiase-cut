"""Words typed in a node's field (重複字串's 字串, a 字串 node...) take every letter: the keys of the area under the mouse - the
preview's G / R / S, the timeline's G, the node editor's N, Tab - stay out while the field has the keyboard. The field is inside the
node editor's graphics view, so the window's focus widget is the view, not the field: those checks look through it."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, fx, library, nodegraph as ng, project, workspace  # noqa: E402
from kiasecut.ui import escapekey  # noqa: E402

APP = QApplication.instance() or QApplication([])
escapekey.install()                                  # (as main() does: Esc leaves a field)


def wait(s=0.15):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class NodeWordsKeys(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        tmp = library.norm(tempfile.mkdtemp(prefix="wordskeys-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        f = tmp + "/one/one.kiasecut.json"
        os.makedirs(tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, f)
        params = assets.make(assets.get("solid.2"), "#808080", "#000000", 640, 360)
        path = assets.store(workspace.media_dir(tmp + "/one"), params)
        c = library.place_item(p, assets.item(params, path), None, 0)
        c["asset"] = params
        self.cid = c["id"]
        eid = edit.add_effect(p, self.cid, fx.GRAPH)["id"]
        self.nid = edit.add_graph_node(p, self.cid, eid, {"type": ng.FILTER, "ref": "builtin:nodes/str_repeat"})
        workspace.save(p, f, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close)
        w.resize(1400, 900)
        w.show()
        w.activateWindow()
        self.assertTrue(w.open_path(f))
        wait(0.4)
        w.timeline.set_selection({self.cid}, self.cid)
        w.open_node_editor(eid)
        wait(0.4)

    def close(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def open_field(self):
        ed = self.win.nodes
        item = ed.view.items_by_id[self.nid]
        row = next(r for r in item.rows if r.get("p") is not None and getattr(r["p"], "type", "") == "string")
        ed.view.setFocus()                                   # (as the click on the field gives it)
        ed.field_clicked(item, row, 0, None)
        wait()
        box = ed.edit_proxy.widget()
        box.setPlainText("")
        self.assertIs(escapekey.typed_in(), box)
        return box

    def type(self, key, text):
        QTest.keyClick(self.win.windowHandle(), key, Qt.NoModifier)
        wait(0.08)

    def test_the_preview_under_the_mouse_does_not_take_the_letters(self):
        box = self.open_field()
        with mock.patch.object(type(self.win.preview), "underMouse", return_value=True):
            for key in (Qt.Key_G, Qt.Key_R, Qt.Key_S):
                self.type(key, "")
        self.assertEqual(box.toPlainText(), "grs")
        self.assertIsNone(self.win.preview.drag)

    def test_the_timeline_under_the_mouse_does_not_grab(self):
        box = self.open_field()
        with mock.patch.object(type(self.win.timeline), "underMouse", return_value=True):
            self.type(Qt.Key_G, "")
        self.assertEqual(box.toPlainText(), "g")
        self.assertIsNone(self.win.timeline.drag)

    def test_n_is_a_letter_not_the_parameter_panel(self):
        box = self.open_field()
        ed = self.win.nodes
        was = ed.panel_btn.isChecked()
        with mock.patch.object(type(ed), "underMouse", return_value=True):
            self.type(Qt.Key_N, "")
        self.assertEqual(box.toPlainText(), "n")
        self.assertEqual(ed.panel_btn.isChecked(), was)

    def click(self, widget, pos):
        QTest.mouseClick(widget, Qt.LeftButton, Qt.NoModifier, pos)
        wait()

    def field_point(self, fx_):
        v = self.win.nodes.view
        item = v.items_by_id[self.nid]
        row = next(r for r in item.rows if r.get("p") is not None and getattr(r["p"], "type", "") == "string")
        box = item.mapRectToScene(item.field_rect(row))
        return v.mapFromScene(box.left() + box.width() * fx_, box.center().y())

    def words(self):
        e = edit.find(self.win.proj, self.cid)[1]["effects"][0]
        return e["params"].get(self.nid + ".text")

    def test_a_click_inside_the_box_moves_the_cursor_and_one_outside_keeps_the_words(self):
        box = self.open_field()
        box.insertPlainText("abc")
        vp = self.win.nodes.view.viewport()
        self.click(vp, self.field_point(0.2))                             # (inside the box: still typing)
        self.assertIsNotNone(self.win.nodes.edit_proxy)
        self.click(vp, self.field_point(0.6))
        self.assertIsNotNone(self.win.nodes.edit_proxy)
        self.click(vp, vp.rect().topLeft() + vp.rect().center() * 0.05)   # (the editor's empty space: kept)
        self.assertIsNone(self.win.nodes.edit_proxy)
        self.assertEqual(self.words(), "abc")

    def test_a_click_in_another_panel_keeps_the_words_and_esc_puts_them_back(self):
        box = self.open_field()
        box.insertPlainText("xyz")
        self.click(self.win.preview, self.win.preview.rect().topLeft() + self.win.preview.rect().center() * 0.1)
        self.assertIsNone(self.win.nodes.edit_proxy)
        self.assertEqual(self.words(), "xyz")
        box = self.open_field()
        box.insertPlainText("gone")
        self.type(Qt.Key_Escape, "")                                       # (as the window gets it)
        wait()
        self.assertIsNone(self.win.nodes.edit_proxy)
        self.assertEqual(self.words(), "xyz")

    def test_the_field_being_typed_in_looks_like_any_field_being_typed_in(self):
        ed = self.win.nodes
        v = ed.view

        def look():
            item = v.items_by_id[self.nid]
            row = next(r for r in item.rows if r.get("p") is not None and getattr(r["p"], "type", "") == "string")
            box = item.field_rect(row)
            v.centerOn(item)
            wait(0.1)
            img = v.viewport().grab().toImage()
            dpr = img.devicePixelRatio()
            spots = [v.mapFromScene(item.mapToScene(box.center().x(), box.bottom() - d)) for d in (0.5, 1.0, 1.5, 2.0)]
            light = max(img.pixelColor(round(a.x() * dpr), round(a.y() * dpr)).lightness() for a in spots)
            return light, (box.x(), box.y(), box.width(), box.height())
        idle, before = look()
        self.assertLess(idle, 200)
        self.open_field()
        typing, after = look()
        self.assertGreater(typing, 240)                                  # (the white line under it, as motion.Frame's)
        self.assertEqual(before, after)                                  # (the same box: nothing moves)

if __name__ == "__main__":
    unittest.main()
