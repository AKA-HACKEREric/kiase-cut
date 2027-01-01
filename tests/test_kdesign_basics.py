"""KiaseDesign's everyday keys: 複製 / 剪下 / 貼上 (Ctrl+C / X / V), 全選 (Ctrl+A), 解散群組 (Ctrl+Shift+G), 移到最上 / 最下層
(Ctrl+Shift+] / [), 隱藏 / 鎖定 (Ctrl+Shift+H / L), 扁平化 (Ctrl+Shift+F: shapes, texts and boolean groups become paths, in place);
the 布林運算 entries have icons; the editing marks are coloured to be seen on a white artboard (KiaseCut's stay white)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project  # noqa: E402
from kiasecut.ui import preview as pvmod  # noqa: E402
from kiasedesign import canvas, document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402

CS = Qt.ControlModifier | Qt.ShiftModifier


def named(w, name):
    return next(c for c in project.walk_clips(w.session.level()["tracks"]) if project.clip_name(c) == name)


def top_names(w):
    return [project.clip_name(c) for c in edit.layers(w.session.level())]


class Base(unittest.TestCase):
    def setUp(self):
        self.w = w = DesignWindow(*document.demo())
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def key(self, k, mods=Qt.ControlModifier):
        self.w.preview.setFocus()
        QTest.keyClick(self.w.preview, k, mods)
        shots.settle()

    def pick(self, *names):
        ids = [named(self.w, n)["id"] for n in names]
        self.w.session.select(set(ids), ids[0])


class KeyTests(Base):
    def test_alt_in_the_middle_of_a_drag_leaves_the_layer_where_it_was(self):
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        s, pv = self.w.session, self.w.preview
        self.pick("Rectangle")
        cid, was = named(self.w, "Rectangle")["id"], dict(named(self.w, "Rectangle")["transform"])
        b, r = pv.selected_box(), pv._rect()
        at = QPointF(r.x() + b.cx / pv.W * r.width(), r.y() + b.cy / pv.H * r.height())

        def send(kind, by, mods):
            q = at + QPointF(by, 0)
            press = kind != QEvent.MouseMove
            QApplication.sendEvent(pv, QMouseEvent(kind, q, pv.mapToGlobal(q), Qt.LeftButton if press else Qt.NoButton,
                                                   Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton, mods))
        send(QEvent.MouseButtonPress, 0, Qt.NoModifier)
        send(QEvent.MouseMove, 20, Qt.NoModifier)
        self.assertIsNotNone(s.live)
        for kind in (QEvent.MouseMove, QEvent.MouseButtonRelease):
            send(kind, 40, Qt.AltModifier)
            self.assertIsNone(s.live)
        self.assertEqual(s.clip(cid)["transform"], was)

    def test_copy_paste_and_cut(self):
        s = self.w.session
        self.pick("Rectangle")
        rect = named(self.w, "Rectangle")
        n = len(edit.layers(s.level()))
        self.key(Qt.Key_C)
        self.key(Qt.Key_V)
        self.assertEqual(len(edit.layers(s.level())), n + 1)
        new = s.selected_clips()
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new[0]["id"], rect["id"])
        self.assertEqual(new[0]["transform"]["x"], rect["transform"]["x"])        # (where it was)
        self.assertEqual(top_names(self.w).count("Rectangle"), 2)
        self.key(Qt.Key_X)
        self.assertEqual(len(edit.layers(s.level())), n)
        self.key(Qt.Key_V)
        self.assertEqual(len(edit.layers(s.level())), n + 1)
        self.w.undo()
        self.assertEqual(len(edit.layers(s.level())), n)

    def test_select_all_ungroup_and_order(self):
        s = self.w.session
        self.key(Qt.Key_A)
        lvl = s.level()
        self.assertEqual(set(s.selected_ids), {c["id"] for c in edit.layers(lvl) if not project.locked(edit.find(lvl, c["id"])[0])})
        self.pick("Group")
        self.key(Qt.Key_G, CS)
        self.assertIn("Star", top_names(self.w))
        self.assertNotIn("Group", top_names(self.w))
        self.assertEqual({c["name"] for c in s.selected_clips()}, {"Star", "Badge"})
        self.pick("Rectangle")
        self.key(Qt.Key_BracketRight, CS)
        self.assertEqual(top_names(self.w)[0], "Rectangle")
        self.key(Qt.Key_BracketLeft, CS)
        self.assertEqual(top_names(self.w)[-1], "Rectangle")

    def test_hide_and_lock(self):
        s = self.w.session
        self.pick("Ellipse")
        cid = named(self.w, "Ellipse")["id"]
        self.key(Qt.Key_H, CS)
        self.assertTrue(edit.find(s.level(), cid)[0].get("hidden"))
        self.w.session.select({cid}, cid)
        self.key(Qt.Key_H, CS)
        self.assertFalse(edit.find(s.level(), cid)[0].get("hidden"))
        self.w.session.select({cid}, cid)
        self.key(Qt.Key_L, CS)
        self.assertTrue(edit.find(s.level(), cid)[0].get("locked"))

    def test_flatten_shapes_texts_and_a_boolean_group(self):
        s = self.w.session
        before = top_names(self.w)
        self.pick("Rectangle", "Title", "Boolean")
        self.key(Qt.Key_F, CS)
        lvl = s.level()
        self.assertEqual(top_names(self.w), before)                               # (each in its place, its name kept)
        for name in ("Rectangle", "Title", "Boolean"):
            c = named(self.w, name)
            self.assertEqual((c.get("asset") or {}).get("family"), "path", name)
            self.assertIn(c["id"], s.selected_ids)
        self.assertFalse(any(c.get("name") in ("Square", "Hole") for c in project.walk_clips(lvl["tracks"])))
        self.w.undo()
        self.assertEqual(named(self.w, "Rectangle")["asset"]["family"], "rect")
        self.assertTrue(project.is_group(named(self.w, "Boolean")))

    def test_flatten_a_shape_inside_a_group_keeps_it_there(self):
        s = self.w.session
        self.pick("Star")
        self.key(Qt.Key_F, CS)
        star = named(self.w, "Star")
        self.assertEqual(star["asset"]["family"], "path")
        self.assertEqual(edit.layer_parent(s.level(), star["id"]), named(self.w, "Group")["id"])


class LookTests(Base):
    def test_boolean_entries_and_flatten_have_icons(self):
        acts = self.w.context.actions
        for op in ("union", "subtract", "intersect", "xor", "flatten"):
            self.assertFalse(acts[op].icon().isNull(), op)
        self.assertEqual(acts["flatten"].text(), "扁平化")

    def test_the_marks_stand_out_on_white_and_kiasecut_keeps_its_own(self):
        marks = self.w.preview.marks
        white = QColor("#ffffff")
        for k in ("frame", "multi", "marquee", "guide", "gap", "handle_edge", "label"):
            c = QColor(marks[k][:7])
            self.assertGreater(abs(c.lightness() - white.lightness()) + abs(c.hue() - white.hue()), 60, k)
        self.assertEqual(pvmod.Preview(interactive=True).marks, pvmod.MARKS)
        self.assertEqual(pvmod.MARKS["guide"], "#e6e6e6")
        self.assertEqual(marks["guide"], canvas.GUIDE)


if __name__ == "__main__":
    unittest.main()
