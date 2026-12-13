"""KiaseDesign's layer list: rows dragged go where the line drawn while dragging shows, as Lunacy's / Figma's list has it -
the upper / lower half of a row, before / after it; the middle half of a group's row (an artboard's too), into it; below
the last layer of a group, the pointer further left puts it in the level round the group. Layers go into and out of
groups, to another artboard and to the pasteboard that way, one undo step each; an artboard's row only goes among the
artboards. KiaseCut's list (nested off) is not changed."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QDragMoveEvent, QDropEvent  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project  # noqa: E402
from kiasecut.ui.layers import PARENT, ROLE  # noqa: E402
from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import AB, DesignWindow  # noqa: E402


class LayerDrag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """畫板 2 (圓形, 矩形) over 畫板 1 (Group, 群組 2 (Title, Boolean) open, Ellipse, Rectangle, Background)."""
        cls.w = w = DesignWindow(*document.demo())
        w.resize(1600, 960)
        w.show()
        shots.settle(10)
        s = w.session
        cls.a = s.kid
        cls.b = s.add_artboard((393, 852))
        s.set_level(cls.a)
        own = [c["id"] for c in edit.layers(s.root["compounds"][cls.a])]
        s.select({own[1], own[2]}, own[1])
        w.layer_action("group")
        shots.settle()
        w.layers.opened.add(s.primary)
        s.set_level(cls.b)
        w.add_shape("shape.rect", QRectF(10, 10, 50, 50))
        shots.settle()
        w.add_shape("shape.circle", QRectF(80, 80, 50, 50))
        shots.settle()
        s.set_level(cls.a)
        w.refresh()
        shots.settle()
        cls.start = cls.names()

    @classmethod
    def tearDownClass(cls):
        cls.w.shutdown()
        cls.w.close()
        cls.w.deleteLater()
        shots.settle()

    def setUp(self):
        self.assertEqual(self.names(), self.start, "each test starts from the same list")
        self.n = len(self.w.session.history.undo_stack)

    def tearDown(self):
        while len(self.w.session.history.undo_stack) > self.n:
            self.w.undo()
        shots.settle()

    @classmethod
    def names(cls):
        """The list's rows as "<indent><name>"."""
        lst, root = cls.w.layers.list, cls.w.session.root
        clips = {c["id"]: c for k in root["compounds"].values() for c in project.walk_clips(k.get("tracks", []))}
        depth, out = {}, []
        for i in range(lst.count()):
            it = lst.item(i)
            cid, p = it.data(ROLE), it.data(PARENT) or ""
            depth[cid] = depth[p] + 1 if p in depth else 0
            name = root["compounds"][cid[len(AB):]].get("name") if cid.startswith(AB) else (clips[cid].get("name") or "")
            out.append("  " * depth[cid] + name)
        return out

    def row(self, name):
        return next(i for i, n in enumerate(self.names()) if n.strip() == name)

    def drag(self, name, onto, where, x=None):
        """Row name dragged onto row onto (where: upper / lower / mid of it; x: px from the list's left) and dropped. The
        line or box drawn while dragging is returned."""
        lst = self.w.layers.list
        lst.clearSelection()
        lst.item(self.row(name)).setSelected(True)
        shots.settle()
        r = lst.visualItemRect(lst.item(self.row(onto)))
        y = {"upper": r.top() + r.height() * 0.15, "mid": r.center().y(), "lower": r.bottom() - r.height() * 0.15}[where]
        pos = QPointF(r.center().x() if x is None else x, y)
        md = QMimeData()
        lst.dragMoveEvent(QDragMoveEvent(pos.toPoint(), Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier))
        hint = lst.hint
        lst.viewport().grab()                                         # (the line / box drawn)
        e = QDropEvent(pos, Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier)
        lst.dropEvent(e)
        self.assertFalse(e.isAccepted(), "Qt never moves the rows itself")
        self.assertIsNone(lst.hint)
        shots.settle()
        return hint

    def expect(self, *rows):
        self.assertEqual(self.names(), list(rows))

    def test_before_and_after_a_row_of_the_same_group(self):
        self.drag("Rectangle", "Ellipse", "upper")
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "  Rectangle", "  Ellipse", "  Background")
        self.w.undo()
        self.drag("Ellipse", "Background", "lower")
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "  Rectangle", "  Background", "  Ellipse")

    def test_into_a_group_on_its_row_and_between_its_layers(self):
        self.assertEqual(self.drag("Rectangle", "群組 2", "mid")[0], "box")
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Rectangle", "    Title", "    Boolean",
                    "  Ellipse", "  Background")
        self.w.undo()
        self.drag("Rectangle", "Boolean", "upper")
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Rectangle", "    Boolean",
                    "  Ellipse", "  Background")
        self.assertEqual(len(self.w.session.history.undo_stack), self.n + 1, "one undo step")

    def test_below_a_groups_last_layer_left_is_out_of_it(self):
        lst = self.w.layers.list
        left = lst.visualItemRect(lst.item(0)).left() + lst.INDENT_AT
        self.drag("Rectangle", "Boolean", "lower")                   # (right: still in the group, at its bottom)
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "    Rectangle", "  Ellipse", "  Background")
        self.w.undo()
        hint = self.drag("Title", "Boolean", "lower", x=left + lst.INDENT + 4)   # (left: the artboard, after the group)
        self.assertEqual(hint[2], left + lst.INDENT)
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Boolean", "  Title",
                    "  Ellipse", "  Rectangle", "  Background")

    def test_out_of_a_group_above_it(self):
        self.drag("Title", "Group", "upper")
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Title", "  Group", "  群組 2", "    Boolean",
                    "  Ellipse", "  Rectangle", "  Background")

    def test_to_another_artboard_in_place_on_the_page(self):
        s = self.w.session
        ell = next(c for c in edit.layers(s.root["compounds"][self.a]) if c.get("name") == "Ellipse")["id"]
        self.drag("Ellipse", "矩形", "upper")
        self.expect("畫板 2", "  圓形", "  Ellipse", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "  Rectangle", "  Background")
        self.assertEqual(document.level_of(s.root, s.page, ell), self.b, "with its id")
        self.w.undo()
        self.drag("Ellipse", "畫板 2", "mid")                         # (on the artboard's row: on top of its layers)
        self.expect("畫板 2", "  Ellipse", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "  Rectangle", "  Background")

    def test_out_of_a_group_to_another_artboard(self):
        self.drag("Title", "圓形", "lower")
        self.expect("畫板 2", "  圓形", "  Title", "  矩形", "畫板 1", "  Group", "  群組 2", "    Boolean",
                    "  Ellipse", "  Rectangle", "  Background")

    def test_after_the_last_artboard_layer_left_is_the_pasteboard(self):
        lst = self.w.layers.list
        left = lst.visualItemRect(lst.item(0)).left() + lst.INDENT_AT
        self.drag("Ellipse", "Background", "lower", x=left - 20)
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "  Rectangle", "  Background", "Ellipse")

    def test_artboards_go_only_among_the_artboards(self):
        self.drag("畫板 1", "畫板 2", "upper")
        self.expect("畫板 1", "  Group", "  群組 2", "    Title", "    Boolean", "  Ellipse", "  Rectangle", "  Background",
                    "畫板 2", "  圓形", "  矩形")
        self.w.undo()
        shots.settle()
        self.drag("畫板 2", "Ellipse", "upper")                       # (among another's layers: after that artboard)
        self.expect("畫板 1", "  Group", "  群組 2", "    Title", "    Boolean", "  Ellipse", "  Rectangle", "  Background",
                    "畫板 2", "  圓形", "  矩形")
        self.w.undo()
        shots.settle()
        before = self.names()
        self.drag("畫板 2", "畫板 1", "mid")                           # (an artboard into an artboard: never)
        self.assertEqual(self.names(), before)

    def test_in_a_scrolled_list(self):
        lst = self.w.layers.list
        self.addCleanup(lambda: (lst.setMinimumHeight(0), lst.setMaximumHeight(16777215)))
        lst.setFixedHeight(90)
        shots.settle()
        lst.scrollToBottom()
        shots.settle()
        self.assertGreater(lst.verticalScrollBar().value(), 0)
        self.drag("Background", "Ellipse", "upper")
        self.expect("畫板 2", "  圓形", "  矩形", "畫板 1", "  Group", "  群組 2", "    Title", "    Boolean",
                    "  Background", "  Ellipse", "  Rectangle")

    def test_a_group_never_goes_into_itself(self):
        self.assertIsNone(self.drag("群組 2", "Title", "lower"))
        self.expect(*self.start)


class KiaseCutListUnchanged(unittest.TestCase):
    def test_nested_is_off_by_default(self):
        from kiasecut.ui.layers import LayerList
        self.assertFalse(LayerList().nested)


if __name__ == "__main__":
    unittest.main()
