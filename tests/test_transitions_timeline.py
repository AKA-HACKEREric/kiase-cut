"""轉場 on the timeline: the block on a junction (picked with a click, its edges dragged to change the length, its menu's
edits), a transition dragged in from the Library landing on the nearest junction, and in the window: the drop, the
inspector's panel, Delete, undo."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragMoveEvent, QDropEvent, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, library, project, transitions, workspace  # noqa: E402
from kiasecut.ui.timeline import HEADER_W, TRANSITION_MIME, Timeline  # noqa: E402
from test_edit import clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
KEY = transitions.KEY
PX = 100.0                         # px per second in these tests


def wait(s=0.2):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


def proj():
    """c1 | c2 | c3 on t0 (each 4 s), c4 alone on t1; a transition (1 s, centred) on c2."""
    p = project.new(1920, 1080, 30)
    p["tracks"] = [
        {"id": "t0", "kind": "video", "name": "v", "clips": [clip("c1", 0, 4 * S), clip("c2", 4 * S, 4 * S), clip("c3", 8 * S, 4 * S)]},
        {"id": "t1", "kind": "video", "name": "v2", "clips": [clip("c4", 1 * S, 2 * S)]},
    ]
    project.refresh_duration(p)
    project.link(p)
    h = edit.History(p)
    kid = h.do("新增轉場", edit.new_transition)
    h.do("轉場", edit.add_transition, "c2", kid)
    return p, h, kid


class Block(unittest.TestCase):
    def setUp(self):
        self.p, self.h, self.kid = proj()
        self.tl = tl = Timeline()
        tl.resize(1400, 300)
        tl.set_project(self.p)
        tl.px_per_s, tl.scroll_s, tl.snapping = PX, 0.0, False
        tl._layout()
        self.row = next(i for i, t in enumerate(tl.rows) if t["id"] == "t0")
        self.actions, self.picked = [], []
        tl.transitionAction.connect(lambda *a: self.actions.append(a))
        tl.transitionPicked.connect(self.picked.append)

    def rect(self, cid="c2"):
        j = transitions.join_of(*edit.find(self.p, cid))
        return self.tl.transition_rect(self.row, j.lo, j.hi)

    def at(self, x, y=None):
        r = self.rect()
        return QPoint(int(round(x)), int(round(r.center().y() if y is None else y)))

    def drag(self, x0, x1, y=None):
        QTest.mousePress(self.tl, Qt.LeftButton, Qt.NoModifier, self.at(x0, y))
        for k in range(1, 6):
            QTest.mouseMove(self.tl, self.at(x0 + (x1 - x0) * k / 5, y))
        QTest.mouseRelease(self.tl, Qt.LeftButton, Qt.NoModifier, self.at(x1, y))

    def test_the_block_lies_over_the_junction_over_most_of_the_clips(self):
        r = self.rect()
        self.assertAlmostEqual(r.left(), HEADER_W + 3.5 * PX, delta=0.01)
        self.assertAlmostEqual(r.right(), HEADER_W + 4.5 * PX, delta=0.01)
        top, h = self.tl.tops[self.row] + 2, self.tl.base_h(self.row) - 6
        self.assertGreaterEqual(r.top(), top)
        self.assertLess(r.bottom(), top + h - 4)                 # (the clips' edges can still be grabbed under it)

    def test_it_is_drawn(self):
        img = QImage(self.tl.size(), QImage.Format_ARGB32)
        self.tl.render(img)
        r = self.rect()
        x, y = int(r.left() + r.width() * 0.75), int(r.top() + r.height() * 0.5)       # (between the X's lines, past the name)
        inside = img.pixelColor(x, y)
        beside = img.pixelColor(int(r.left() - 30), y)                                  # the clip alone
        self.assertGreater(inside.lightness(), beside.lightness() + 20)
        plain = inside.lightness()
        self.tl.pick_transition("c2")
        self.tl.render(img)
        self.assertGreater(img.pixelColor(x, y).lightness(), plain)                    # picked: brighter

    def test_a_click_picks_it_and_lets_the_clips_go(self):
        tl = self.tl
        tl.select(edit.find(self.p, "c4")[1])
        self.assertEqual(tl.selected_ids, {"c4"})
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, self.at(self.rect().center().x()))
        self.assertEqual((tl.picked_transition, tl.selected_ids, self.picked[-1]), ("c2", set(), "c2"))
        self.assertEqual(self.actions, [])
        # a click on a clip picks the clip and lets the block go
        c3 = self.tl.clip_rect("c3")
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(c3.center().x()), int(c3.center().y())))
        self.assertEqual((tl.picked_transition, tl.selected_ids, self.picked[-1]), (None, {"c3"}, ""))
        # under the block the clips are still there to click
        r = self.rect()
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, self.at(r.left() + 10, r.bottom() + 5))
        self.assertEqual((tl.picked_transition, tl.selected_ids), (None, {"c1"}))

    def test_a_double_click_on_the_block_does_not_enter_the_clip_under_it(self):
        entered = []
        self.tl.clipAction.connect(lambda *a: entered.append(a))
        c2 = edit.find(self.p, "c2")[1]
        c2.update(type="compound", compound_id=self.p["active_timeline"])
        r = self.rect()
        QTest.mouseDClick(self.tl, Qt.LeftButton, Qt.NoModifier, self.at(r.right() - 20))
        self.assertEqual(entered, [])
        QTest.mouseDClick(self.tl, Qt.LeftButton, Qt.NoModifier, self.at(r.right() + 60))
        self.assertEqual(entered, [("enter", "c2")])

    def test_dragging_an_edge_changes_the_length(self):
        r = self.rect()
        self.drag(r.right() - 1, r.right() + 50)                 # the end edge 0.5 s later: centred, so both sides grow
        self.assertEqual(self.actions[-1], ("duration", "c2", 2 * S))
        self.assertEqual(self.tl.picked_transition, "c2")
        self.actions.clear()
        self.drag(r.left() + 1, r.left() + 25)                   # the start edge 0.25 s later: shorter
        self.assertEqual(self.actions[-1][:2], ("duration", "c2"))
        self.assertAlmostEqual(self.actions[-1][2], S // 2, delta=S // 25)
        frame = S / 30
        self.assertAlmostEqual(self.actions[-1][2] / frame, round(self.actions[-1][2] / frame), places=3)     # on frames

    def test_the_length_stops_at_what_the_clips_allow_and_at_one_frame(self):
        r = self.rect()
        self.drag(r.right() - 1, r.right() + 1200)
        self.assertEqual(self.actions[-1], ("duration", "c2", 8 * S))
        self.drag(r.right() - 1, r.center().x())
        self.assertEqual(self.actions[-1], ("duration", "c2", round(S / 30)))

    def test_the_edit_changes_the_project_and_the_block(self):
        self.tl.transitionAction.connect(lambda what, cid, v: self.h.do("轉場長度", edit.set_transition_duration, cid, v))
        r = self.rect()
        self.drag(r.right() - 1, r.right() + 50)
        self.tl.set_project(self.p, keep_view=True)
        self.assertEqual(edit.find(self.p, "c2")[1][KEY]["duration_us"], 2 * S)
        self.assertAlmostEqual(self.rect().width(), 2 * PX, delta=0.01)
        self.assertEqual(self.tl.picked_transition, "c2")
        self.h.undo()
        self.tl.set_project(self.p, keep_view=True)
        self.assertAlmostEqual(self.rect().width(), 1 * PX, delta=0.01)

    def test_an_aligned_one_is_dragged_by_its_free_edge(self):
        self.h.do("轉場對齊", edit.set_transition_align, "c2", "end")       # 3 s - 4 s
        self.tl.set_project(self.p, keep_view=True)
        r = self.rect()
        self.assertEqual(self.tl._tx_hit(QPointF(r.right() - 1, r.center().y()))[2], "body")     # (the junction itself)
        self.drag(r.left() + 1, r.left() - 100)
        self.assertEqual(self.actions[-1], ("duration", "c2", 2 * S))

    def test_a_body_drag_changes_nothing(self):
        self.h.do("轉場長度", edit.set_transition_duration, "c2", 4 * S)
        self.tl.set_project(self.p, keep_view=True)
        r = self.rect()
        self.drag(r.center().x(), r.center().x() + 80)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.tl.picked_transition, "c2")

    def test_a_narrow_block_can_still_be_grabbed(self):
        self.h.do("轉場長度", edit.set_transition_duration, "c2", S // 30)
        self.tl.set_project(self.p, keep_view=True)
        r = self.rect()
        self.assertGreaterEqual(r.width(), 12)
        self.drag(r.right() - 2, r.right() + 48)
        self.assertEqual(self.actions[-1][:2], ("duration", "c2"))
        self.assertGreater(self.actions[-1][2], S // 2)

    def test_a_locked_track_s_block_is_not_grabbed(self):
        self.p["tracks"][0]["locked"] = True
        r = self.rect()
        self.assertIsNone(self.tl._tx_hit(QPointF(r.center().x(), r.center().y())))

    def test_the_picked_block_goes_when_its_transition_does(self):
        self.tl.pick_transition("c2")
        self.h.do("移動", edit.move, "c2", 20 * S)
        self.tl.set_project(self.p, keep_view=True)
        self.assertEqual((self.tl.picked_transition, self.picked[-1]), (None, ""))

    def test_held_frames_are_marked(self):
        """Videos with no spare material: the half of the block that holds a frame is hatched in the warning colour."""
        from kiasecut import theme
        t = self.p["tracks"][0]
        for c, src in zip(t["clips"][:2], (0, 0)):
            c.update(type="video", source_start_us=src)
            c["media"] = {"path": "x.mp4", "width": 1920, "height": 1080, "duration_us": 4 * S}
        j = transitions.join_of(t, t["clips"][1])
        self.assertEqual(transitions.held(j), (S // 2, S // 2))
        img = QImage(self.tl.size(), QImage.Format_ARGB32)
        self.tl.render(img)
        r = self.rect()
        warn = theme.q("warning")
        found = sum(1 for x in range(int(r.left()) + 1, int(r.right()) - 1) for y in range(int(r.top()) + 2, int(r.bottom()) - 2)
                    if abs(img.pixelColor(x, y).hue() - warn.hue()) < 12 and img.pixelColor(x, y).saturation() > 120)
        self.assertGreater(found, 30)
        t["clips"][0]["media"]["duration_us"] = 9 * S            # material on both sides: no mark
        t["clips"][1]["source_start_us"] = 2 * S
        t["clips"][1]["media"]["duration_us"] = 9 * S
        self.tl.render(img)
        found = sum(1 for x in range(int(r.left()) + 1, int(r.right()) - 1) for y in range(int(r.top()) + 2, int(r.bottom()) - 2)
                    if abs(img.pixelColor(x, y).hue() - warn.hue()) < 12 and img.pixelColor(x, y).saturation() > 120)
        self.assertLess(found, 10)                               # (the hatching is hundreds: a stray edge pixel of the block's own colours is not it)


class Replaced(unittest.TestCase):
    def test_a_transition_dropped_anywhere_on_a_block_replaces_it(self):
        p, _h, _kid = proj()
        tl = Timeline()
        tl.resize(1400, 300)
        tl.set_project(p)
        tl.px_per_s, tl.scroll_s = 200, 0.0
        tl._layout()
        row = next(i for i, t in enumerate(tl.rows) if t["id"] == "t0")
        j = transitions.join_of(tl.rows[row], edit.find(p, "c2")[1])
        r = tl.transition_rect(row, j.lo, j.hi)
        far = QPointF(r.left() + 3, r.center().y())                  # (more than TX_DROP_PX from the junction itself)
        self.assertGreater(abs(far.x() - tl._x(4.0)), 0)
        self.assertEqual(tl._junction_at(far)[1]["id"], "c2")
        got = []
        tl.transitionAction.connect(lambda *a: got.append(a))
        self.assertTrue(r.height() > tl.base_h(row) * 0.6)            # (over most of the clips: it reads as them lying on each other)


class Dropped(unittest.TestCase):
    def setUp(self):
        self.p, self.h, self.kid = proj()
        self.tl = tl = Timeline()
        tl.resize(1400, 300)
        tl.set_project(self.p)
        tl.px_per_s, tl.scroll_s = PX, 0.0
        tl._layout()
        self.row = next(i for i, t in enumerate(tl.rows) if t["id"] == "t0")
        self.dropped = []
        tl.transitionDropped.connect(lambda ref, cid: self.dropped.append((ref, cid)))

    def drop(self, x, row=None, ref="builtin:fade"):
        md = QMimeData()
        md.setData(TRANSITION_MIME, ref.encode("utf-8"))
        row = self.row if row is None else row
        pos = QPointF(x, self.tl.tops[row] + 10)
        move = QDragMoveEvent(pos.toPoint(), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        self.tl.dragMoveEvent(move)
        lit = self.tl.drop_join
        e = QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        self.tl.dropEvent(e)
        return move.isAccepted(), lit

    def test_it_lands_on_the_junction_nearest_the_pointer(self):
        ok, lit = self.drop(HEADER_W + 8 * PX + 30)                  # 0.3 s past the c2 | c3 junction
        self.assertTrue(ok)
        self.assertEqual(lit[1]["id"], "c3")
        self.assertEqual(self.dropped, [("builtin:fade", "c3")])
        self.assertIsNone(self.tl.drop_join)
        self.drop(HEADER_W + 4 * PX - 20)                            # on a junction that has one: it takes its place
        self.assertEqual(self.dropped[-1], ("builtin:fade", "c2"))

    def test_nowhere_near_a_junction_it_is_refused(self):
        ok, lit = self.drop(HEADER_W + 6 * PX)                       # the middle of c2
        self.assertFalse(ok)
        self.assertIsNone(lit)
        other = next(i for i, t in enumerate(self.tl.rows) if t["id"] == "t1")
        ok, lit = self.drop(HEADER_W + 1 * PX, row=other)            # c4's start: nothing ends there
        self.assertFalse(ok)
        self.assertEqual(self.dropped, [])


class InTheWindow(unittest.TestCase):
    """The whole way: a transition put on a junction, its panel in the inspector, Delete, undo."""

    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="transitions-", dir="/mnt/data" if os.path.isdir("/mnt/data") else None))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        self.ids = []
        for i, colour in enumerate(("#c02828", "#2840d0", "#28a040")):
            params = assets.make(assets.get("solid.custom"), colour, "#000000", 640, 360)
            path = assets.store(workspace.media_dir(self.tmp + "/one"), params)
            c = library.place_item(p, assets.item(params, path), p["tracks"][0]["id"] if p["tracks"] else None, i * 2 * S)
            c["asset"] = params
            c["duration_us"] = 2 * S
            self.ids.append(c["id"])
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1300, 800)
        w.show()
        self.assertTrue(w.open_path(self.file))
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def tx(self, cid):
        return edit.find(self.win.proj, cid)[1].get(KEY)

    def test_drop_panel_edits_delete_and_undo(self):
        w, (a, b, c) = self.win, self.ids
        self.assertEqual([k["start_us"] for k in w.proj["tracks"][0]["clips"]], [0, 2 * S, 4 * S])
        kid = w.apply_root("新增轉場", edit.new_transition)
        w.timeline.transitionDropped.emit(kid, b)                    # (what a drop from the Library's tab sends)
        wait()
        self.assertEqual((self.tx(b)["id"], self.tx(b)["duration_us"], self.tx(b)["align"]), (kid, S, "center"))
        self.assertEqual(w.timeline.picked_transition, b)
        panel = w.inspector.transition
        self.assertTrue(panel.isVisible())
        self.assertFalse(w.inspector.body.isVisible())
        self.assertAlmostEqual(panel.widgets["length"].value(), 1.0)
        # the panel's edits
        panel.lengthChosen.emit(b, 2 * S)
        wait(0.05)
        self.assertEqual(self.tx(b)["duration_us"], 2 * S)
        self.assertAlmostEqual(panel.widgets["length"].value(), 2.0)
        panel.alignChosen.emit(b, "start")
        panel.fadeChosen.emit(b, "linear")
        wait(0.05)
        self.assertEqual((self.tx(b)["align"], self.tx(b)["sound"]["fade"]), ("start", "linear"))
        self.assertEqual(panel.widgets["align"].currentData(), "start")
        self.assertEqual(w.timeline.picked_transition, b)            # (still picked after each edit)
        # the timeline's own actions go the same way
        w.timeline.transitionAction.emit("align", b, "center")
        w.timeline.transitionAction.emit("duration", b, S)
        wait(0.05)
        self.assertEqual((self.tx(b)["align"], self.tx(b)["duration_us"]), ("center", S))
        # the preview shows the mix in the overlap and the plain clips outside it
        self.assertTrue(transitions.used(w.proj))
        # picking a clip brings the clips' form back
        w.timeline.select(edit.find(w.proj, a)[1])
        wait(0.05)
        self.assertFalse(panel.isVisible())
        self.assertTrue(w.inspector.body.isVisible())
        # Delete with the block picked takes the transition, not a clip
        w.timeline.pick_transition(b)
        wait(0.05)
        self.assertTrue(panel.isVisible())
        w.do_delete()
        wait(0.05)
        self.assertIsNone(self.tx(b))
        self.assertEqual(len(w.proj["tracks"][0]["clips"]), 3)
        self.assertIsNone(w.timeline.picked_transition)
        self.assertFalse(panel.isVisible())
        w.do_undo()
        wait(0.05)
        self.assertEqual(self.tx(b)["duration_us"], S)
        w.do_redo()
        wait(0.05)
        self.assertIsNone(self.tx(b))

    def test_a_built_in_from_the_library_tab(self):
        w, (a, b, c) = self.win, self.ids
        self.assertIn("transitions", w.browsers)
        lib = w.transitions_page.get()
        w.timeline.transitionDropped.emit("builtin:black", b)        # dragged onto the junction
        wait()
        self.assertEqual(self.tx(b)["id"], "tx_black")
        panel = w.inspector.transition
        self.assertIn(("param", "p1"), panel.widgets)                # its colour
        self.assertEqual(panel.widgets[("param", "p1")].text(), "#000000")
        w.timeline.select(edit.find(w.proj, c)[1])                   # a double-click in the tab: onto the selected clip's junction
        lib.chosen.emit("builtin:fade")
        wait()
        self.assertEqual(self.tx(c)["id"], "tx_fade")
        self.assertEqual(w.timeline.picked_transition, c)
        lib.chosen.emit("builtin:white")                             # ... or in place of the picked one
        wait()
        self.assertEqual((self.tx(c)["id"], self.tx(b)["id"]), ("tx_white", "tx_black"))
        self.assertNotIn("tx_fade", [it.data(0, 0x100)[1] if isinstance(it.data(0, 0x100), (list, tuple)) else None
                                     for it in w.compounds._items()])       # (not in the 複合片段 list)

    def test_parameters_in_the_panel(self):
        w, (a, b, c) = self.win, self.ids
        kid = w.apply_root("新增轉場", edit.new_transition)

        def with_colour(root):
            comp = root["compounds"][kid]
            layer = dict(transitions.slots(comp)["a"], id=edit.new_clip_id(), name="色")
            layer.pop(transitions.SLOT)
            comp["tracks"].append({"id": "txc", "kind": "video", "name": "c", "clips": [layer]})
            comp["params"].append({"id": "p1", "name": "顏色", "kind": "color", "binds": [[layer["id"], "color"]]})
        w.apply_root("加參數", with_colour)
        w.timeline.transitionDropped.emit(kid, b)
        wait()
        panel = w.inspector.transition
        self.assertIn(("param", "p1"), panel.widgets)
        self.assertFalse(panel.widgets[("reset", "p1")].isEnabled())
        panel.paramChosen.emit(b, "p1", [1.0, 0.0, 0.0, 1.0])
        wait(0.05)
        self.assertEqual(self.tx(b)["params"], {"p1": [1.0, 0.0, 0.0, 1.0]})
        self.assertEqual(panel.widgets[("param", "p1")].text(), "#ff0000")
        self.assertTrue(panel.widgets[("reset", "p1")].isEnabled())
        panel.widgets[("reset", "p1")].click()
        wait(0.05)
        self.assertEqual(self.tx(b)["params"], {})

    def test_save_and_open_again(self):
        w, (a, b, c) = self.win, self.ids
        kid = w.apply_root("新增轉場", edit.new_transition)
        w.timeline.transitionDropped.emit(kid, b)
        wait()
        w.save_project()
        wait(0.05)
        w.dirty = False
        w.close_project()
        self.assertTrue(w.open_path(self.file))
        wait()
        self.assertEqual((self.tx(b)["id"], self.tx(b)["duration_us"]), (kid, S))
        self.assertEqual(w.proj["tracks"][0].get(transitions.FLAG), 1)
        self.assertEqual(transitions.overlaps(w.proj["tracks"][0]), [(1_500_000, 2_500_000)])

    def test_project_tab_edit_page_fixed_sections_and_overlap(self):
        """第二階段 in the window: 本專案 lists the project's transitions; 編輯 opens one in a tab of its own (a built-in: the
        project's copy) whose ruler is in %; its 固定長度 comes from the In / Out range; Shift + drag lays a clip over another."""
        w, (a, b, c) = self.win, self.ids
        page = w.project_transitions_page.get()
        w.new_transition()
        wait(0.1)
        kid = next(k for k, comp in w.proj["compounds"].items() if transitions.is_transition(comp))
        self.assertEqual(page.list.count(), 1)
        self.assertEqual(w.timeline.transition_level(), w.proj["compounds"][kid])          # (opened in its tab)
        w.timeline.grab()                                                                  # (the % ruler paints)
        w.timeline.mark_in, w.timeline.mark_out = 0, 6                                     # 0 - 0.2 s of it
        w.timeline.fixedRequested.emit(0, 200_000, True)
        wait(0.05)
        self.assertEqual(w.proj["compounds"][kid][transitions.FIXED], [[0, 200_000]])
        w.timeline.grab()
        self.assertTrue(w.nodes.in_transition)
        comp = w.proj["compounds"][kid]                                                    # 召回: B deleted by mistake
        bid = transitions.slots(comp)["b"]["id"]
        w.apply("刪", lambda lvl: [t.__setitem__("clips", [c for c in t["clips"] if c["id"] != bid]) for t in lvl["tracks"]])
        wait(0.05)
        from kiasecut.ui.menukeys import Menu
        m = Menu(w.timeline)
        self.assertTrue(w.timeline._summon_items(m))
        self.assertEqual([a.text() for a in m.actions()], ["召回 B"])
        w.timeline.clipAction.emit("summon:b", "")
        wait(0.05)
        self.assertIn("b", transitions.slots(w.proj["compounds"][kid]))
        self.assertFalse(w.timeline._summon_items(Menu(w.timeline)))
        w.edit_transition(transitions.BUILTIN + "black")                                  # a built-in: into the project, opened
        wait(0.1)
        self.assertIn("tx_black", w.proj["compounds"])
        self.assertIs(w.timeline.transition_level(), w.proj["compounds"]["tx_black"])
        self.assertEqual(page.list.count(), 2)
        w.open_tab(project.timelines(w.proj)[0][0])                                        # back to the timeline
        wait(0.1)
        self.assertIsNone(w.timeline.transition_level())
        w.timeline.overlapRequested.emit(b, int(1.5 * S), w.proj["tracks"][0]["id"])     # b laid 0.5 s over a's tail
        wait(0.05)
        x = self.tx(b)
        self.assertEqual((x["id"], x["align"], x["live"], x["duration_us"]), ("tx_fade", "end", True, S // 2))
        w.edit_transition(transitions.BUILTIN + "black")                                  # (its tab open again)
        wait(0.1)
        from unittest import mock
        with mock.patch("kiasecut.ui.ask.question", return_value=True):
            w.delete_transition("tx_black")
        wait(0.1)
        self.assertNotIn("tx_black", w.proj["compounds"])
        self.assertEqual(page.list.count(), 2)                                             # (the new one and tx_fade)
        w.timeline.grab()


if __name__ == "__main__":
    unittest.main()
