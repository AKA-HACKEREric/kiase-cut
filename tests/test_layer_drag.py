"""KiaseCut's layer list (a static compound's layers): rows dragged go where the line drawn while dragging shows, as in
KiaseDesign (Lunacy's / Figma's list) - the upper / lower half of a row, before / after it; the middle half of a group's
row, into it; below a group's last layer, further left = out of it. One undo step each; media dropped go to the same
place."""
import copy
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import edit  # noqa: E402
from kiasecut.ui.layers import PARENT, ROLE, LayerPanel  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from test_groups import scene  # noqa: E402


class LayerDrag(unittest.TestCase):
    def setUp(self):
        self.p = p = scene()                                   # t0: c1 0-2, c2 5-7; t1: c4 1-3; t2 audio c3
        self.g = edit.make_group(p, p, ["c1", "c4"])["id"]
        self.h = edit.History(p)
        self.panel = panel = LayerPanel()
        panel.list.nested = True
        panel.list.setDropIndicatorShown(False)
        panel.resize(320, 400)
        panel.opened.add(self.g)
        self.win = win = SimpleNamespace(
            proj=p, container=lambda root=None: p, layers=panel, timeline=SimpleNamespace(open_groups=set()),
            apply_root=lambda label, fn: self.h.do(label, fn), _update_layers=self.fill)
        panel.dropped.connect(lambda ids, parent, order: MainWindow.layers_dropped(win, ids, parent, order))
        self.fill()
        panel.show()
        self.addCleanup(panel.close)

    def fill(self):
        self.panel.set_layers(self.p, set(), None)

    def names(self):
        lst = self.panel.list
        depth, out = {}, []
        for i in range(lst.count()):
            it = lst.item(i)
            cid, par = it.data(ROLE), it.data(PARENT) or ""
            depth[cid] = depth[par] + 1 if par in depth else 0
            out.append("  " * depth[cid] + ("g" if cid == self.g else cid))
        return out

    def pos(self, onto, where, x=None):
        lst = self.panel.list
        r = lst.visualItemRect(lst.item(self.names().index(next(n for n in self.names() if n.strip() == onto))))
        y = {"upper": r.top() + r.height() * 0.15, "mid": r.center().y(), "lower": r.bottom() - r.height() * 0.15}[where]
        return QPointF(r.center().x() if x is None else x, y)

    def drag(self, name, onto, where, x=None):
        lst = self.panel.list
        lst.clearSelection()
        lst.item([n.strip() for n in self.names()].index(name)).setSelected(True)
        pos = self.pos(onto, where, x)
        md = QMimeData()
        lst.dragMoveEvent(QDragMoveEvent(pos.toPoint(), Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier))
        hint = lst.hint
        lst.viewport().grab()
        e = QDropEvent(pos, Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier)
        lst.dropEvent(e)
        self.assertFalse(e.isAccepted())
        return hint

    def left(self):
        lst = self.panel.list
        return lst.visualItemRect(lst.item(0)).left() + lst.INDENT_AT

    def expect(self, *rows):
        self.assertEqual(self.names(), list(rows))

    def test_start(self):
        self.expect("g", "  c4", "  c1", "c2")

    def test_before_a_row_of_the_level(self):
        self.drag("c2", "g", "upper")
        self.expect("c2", "g", "  c4", "  c1")
        self.assertEqual(len(self.h.undo_stack), 1)

    def test_into_a_group_on_its_row_and_between_its_layers(self):
        self.assertEqual(self.drag("c2", "g", "mid")[0], "box")
        self.expect("g", "  c2", "  c4", "  c1")
        self.h.undo()
        self.fill()
        self.drag("c2", "c1", "upper")
        self.expect("g", "  c4", "  c2", "  c1")
        self.assertEqual(len(self.h.undo_stack), 1)

    def test_below_a_groups_last_layer_left_is_out_of_it(self):
        self.drag("c4", "c1", "lower")                                   # (right: still in it, at its bottom)
        self.expect("g", "  c1", "  c4", "c2")
        self.h.undo()
        self.fill()
        hint = self.drag("c4", "c1", "lower", x=self.left() + 4)          # (left: the level, after the group)
        self.assertEqual(hint[2], self.left())
        self.expect("g", "  c1", "c4", "c2")

    def test_out_of_a_group_above_it_and_to_the_end(self):
        self.drag("c4", "g", "upper")
        self.expect("c4", "g", "  c1", "c2")
        self.h.undo()
        self.fill()
        self.drag("c1", "c2", "lower")
        self.expect("g", "  c4", "c2", "c1")

    def test_a_group_never_goes_into_itself(self):
        self.assertIsNone(self.drag("g", "c4", "lower"))
        self.expect("g", "  c4", "  c1", "c2")
        self.assertEqual(len(self.h.undo_stack), 0)

    def test_in_a_scrolled_list(self):
        for i in range(12):
            self.p["tracks"].insert(0, {"id": f"x{i}", "kind": "video", "name": "", "clips": [
                dict(copy.deepcopy(edit.find(self.p, "c2")[1]), id=f"z{i}", start_us=0)]})
        self.panel.list.setFixedHeight(120)
        self.fill()
        self.panel.list.scrollToBottom()
        APP.processEvents()
        self.assertGreater(self.panel.list.verticalScrollBar().value(), 0)
        names = [n.strip() for n in self.names()]
        self.assertEqual(names[-2:], ["z10", "z11"])
        self.drag("z11", "z10", "upper")
        self.assertEqual([n.strip() for n in self.names()][-2:], ["z11", "z10"])

    def test_media_dropped_go_where_the_line_shows(self):
        lst = self.panel.list
        self.assertEqual(lst.drop_target(self.pos("g", "mid")), (self.g, 0))
        self.assertEqual(lst.drop_target(self.pos("c1", "upper")), (self.g, 1))
        self.assertEqual(lst.drop_target(self.pos("c1", "lower")), (self.g, 2))
        self.assertEqual(lst.drop_target(self.pos("c1", "lower", x=self.left() + 4)), ("", 1))
        self.assertEqual(lst.drop_target(self.pos("c2", "lower")), ("", 2))


class WindowWiring(unittest.TestCase):
    def test_the_window_uses_the_lines(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.assertTrue(win.layers.list.nested)
        self.assertFalse(win.layers.list.showDropIndicator())


if __name__ == "__main__":
    unittest.main()
