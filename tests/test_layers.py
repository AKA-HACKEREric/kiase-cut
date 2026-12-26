"""The static compound editor's layers: listed top first, restacked one per track, each
keeping its own track's switches; sound stays below."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import edit, project  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from test_edit import S, clip, proj  # noqa: E402


class LayerTests(unittest.TestCase):
    def test_order(self):
        p = proj()                                             # t0: c1, c2; t1 empty; audio
        p["tracks"][1]["clips"].append(clip("c4", 0, S))
        p["tracks"][1]["hidden"] = True
        tracks = p["tracks"]
        self.assertEqual([c["id"] for c in edit.layers(p)], ["c4", "c1", "c2"])
        edit.set_layer_order(p, ["c2", "c4", "c1"])
        self.assertIs(p["tracks"], tracks)                      # (the same list: the timeline's)
        self.assertEqual([c["id"] for c in edit.layers(p)], ["c2", "c4", "c1"])
        self.assertTrue(all(len(t["clips"]) == 1 for t in p["tracks"]))
        self.assertTrue(next(t for t in p["tracks"] if t["clips"][0]["id"] == "c4").get("hidden"))
        self.assertEqual(p["tracks"][-1]["kind"], "audio")
        self.assertEqual(len({t["id"] for t in p["tracks"]}), len(p["tracks"]))
        with self.assertRaises(edit.EditError):
            edit.set_layer_order(p, ["c2", "c4"])               # every layer, or none


class CtrlDTests(unittest.TestCase):
    """Ctrl+D clears the selection of the list that has the focus (the layers, the media library)."""
    def test_lists_deselect(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QListWidgetItem, QTreeWidgetItem
        from kiasecut.ui.layers import LayerList
        from kiasecut.ui.library import Tree
        QApplication.instance() or QApplication([])
        lst, tree = LayerList(), Tree()
        for _ in range(3):
            lst.addItem(QListWidgetItem("x"))
            tree.addTopLevelItem(QTreeWidgetItem(["x"]))
        for w, items in ((lst, [lst.item(i) for i in range(3)]), (tree, [tree.topLevelItem(i) for i in range(3)])):
            for it in items:
                it.setSelected(True)
            e = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_D, Qt.ControlModifier)
            e.ignore()
            w.event(e)
            self.assertTrue(e.isAccepted())
            QTest.keyClick(w, Qt.Key_D, Qt.ControlModifier)
            self.assertEqual(len(w.selectedItems()), 0)

    def test_shift_d_runs_the_lists_copy(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QListWidgetItem, QTreeWidgetItem
        from kiasecut.ui.layers import LayerPanel
        from kiasecut.ui.vfxnodes import VfxNodePanel
        QApplication.instance() or QApplication([])
        got = []
        vp = VfxNodePanel()
        vp.copyRequested.connect(got.append)
        it = QTreeWidgetItem(["n"])
        it.setData(0, Qt.UserRole, ("vfx", "v1"))
        vp.list.addTopLevelItem(it)
        vp.list.setCurrentItem(it)
        QTest.keyClick(vp.list, Qt.Key_D, Qt.ShiftModifier)
        self.assertEqual(got, ["v1"])
        lp = LayerPanel()
        acts = []
        lp.actionRequested.connect(acts.append)
        QTest.keyClick(lp.list, Qt.Key_D, Qt.ShiftModifier)
        self.assertEqual(acts, [])                                  # (no layer selected: nothing to copy)
        lp.list.addItem(QListWidgetItem("x"))
        lp.list.item(0).setSelected(True)
        QTest.keyClick(lp.list, Qt.Key_D, Qt.ShiftModifier)
        self.assertEqual(acts, ["copy"])


if __name__ == "__main__":
    unittest.main()


class LayerDropTests(unittest.TestCase):
    """Media dropped on the layer list become layers where they were dropped (one undo step)."""

    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])

    def level(self):
        p = proj()
        p["tracks"][1]["clips"].append(clip("c4", 0, S))
        edit.set_layer_order(p, ["c4", "c1", "c2"])
        return p

    def test_params_only_for_a_component(self):
        """Only a component takes parameters: a plain compound has no 參數 box at all; a component shows its list."""
        from kiasecut.ui.layers import LayerPanel
        panel = LayerPanel()
        panel.resize(300, 500)
        panel.show()
        p = self.level()
        panel.set_layers(p, set(), None)
        self.assertFalse(panel.params_box.isVisible())
        p["params"] = []
        p["component"] = True
        panel.set_layers(p, set(), None)
        self.assertTrue(panel.params.isVisible())

    def test_list_reports_where(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from kiasecut.ui.layers import LayerPanel
        from kiasecut.ui.timeline import FX_MIME, MEDIA_MIME
        panel = LayerPanel()
        panel.resize(300, 300)
        panel.show()
        p = self.level()
        panel.set_layers(p, set(), None)
        got = []
        panel.mediaDropped.connect(lambda ids, paths, at, g: got.append((ids, paths, at)))
        panel.fxDropped.connect(lambda ref, cid, at: got.append((ref, cid, at)))
        lst = panel.list

        def drop(md, row, low):
            r = lst.visualItemRect(lst.item(row))
            pos = QPointF(r.center().x(), r.bottom() - 2 if low else r.top() + 2)
            lst.dropEvent(QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        md = QMimeData()
        md.setData(MEDIA_MIME, b"m1,m2")
        drop(md, 0, low=True)                                        # below the top layer
        fx = QMimeData()
        fx.setData(FX_MIME, "builtin:blur".encode())
        drop(fx, 2, low=False)
        self.assertEqual(got, [(["m1", "m2"], [], 1), ("builtin:blur", "c2", 2)])
        got.clear()
        fx2 = QMimeData()
        fx2.setData(FX_MIME, "builtin:blur".encode())
        low = lst.visualItemRect(lst.item(lst.count() - 1)).bottom()
        lst.dropEvent(QDropEvent(QPointF(20, low + 40), Qt.CopyAction, fx2, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(got, [("builtin:blur", "", 0)])                  # under the list: on top, where it works on the layers

    def test_new_layers_go_where_dropped(self):
        from types import SimpleNamespace
        from kiasecut import library
        from kiasecut.ui.main_window import MainWindow
        p = self.level()
        h = edit.History(p)
        it = {"id": "m9", "name": "n.png", "path": "n.png", "kind": "image", "width": 10, "height": 10,
              "folder": None}
        win = SimpleNamespace(proj=p, layer_drop_at=None, container=lambda *_: p, editing_static=lambda: True)

        def place_media(ident, track_id, start):                     # as the window does it
            h.do("加入素材", lambda q: library.place_item(q, it, track_id or None, start))
            MainWindow._place_dropped_layers(win)
        win.place_media = place_media
        win._place_idents = lambda ids, tid, start: MainWindow._place_idents(win, ids, tid, start)
        MainWindow.layer_drop(win, ["m9"], [], 2)
        order = [c["id"] for c in edit.layers(p)]
        self.assertEqual(order[:2], ["c4", "c1"])
        self.assertEqual(edit.find(p, order[2])[1]["media"]["path"], "n.png")
        self.assertEqual(order[3:], ["c2"])
        self.assertIsNone(win.layer_drop_at)
        self.assertEqual(len(h.undo_stack), 1)
        h.undo()
        self.assertEqual([c["id"] for c in edit.layers(p)], ["c4", "c1", "c2"])
        h.redo()
        self.assertEqual(len(edit.layers(p)), 4)
        self.assertEqual(edit.layers(p)[2]["media"]["path"], "n.png")    # (redone in its place)

    def test_filter_layer_dropped_on_the_list(self):
        """An effect dropped between layers: a filter layer there, and the refresh after it goes
        through (it stopped half way, so the list and the picture did not show it)."""
        from types import SimpleNamespace
        from kiasecut.ui.main_window import MainWindow
        p = self.level()
        h = edit.History(p)
        win = SimpleNamespace(proj=p, layer_drop_at=None, container=lambda *_: p, editing_static=lambda: True)

        def add_filter_clip(ref, track_id="", start_us=None, effect=None):     # as the window does it
            h.do("新增效果片段", lambda q: edit.add_filter_clip(q, ref, 0, own_track=True))
            MainWindow._place_dropped_layers(win)
        win.add_filter_clip = add_filter_clip
        MainWindow.layer_fx_drop(win, "builtin:invert", "", 1)
        order = edit.layers(p)
        self.assertEqual([c["type"] for c in order][1], "filter")              # under the top layer
        self.assertIsNone(win.layer_drop_at)

    def test_one_frame(self):
        """A static compound is one frame: every layer at 0 for that frame, a second clip of a
        track on a track of its own above it, inside groups too."""
        p = self.level()
        p["tracks"][0]["clips"].append(clip("late", 5 * S, S))
        g = edit.make_group(p, p, ["c1"])
        g["tracks"][0]["clips"].append(clip("late2", 3 * S, S))
        edit.flatten_static(p, 30)
        frame = round(S / 30)
        clips = [c for t in project.all_tracks(p["tracks"]) for c in t["clips"]]
        self.assertEqual({(c["start_us"], c["duration_us"]) for c in clips}, {(0, frame)})
        self.assertTrue(all(len(t["clips"]) <= 1 for t in project.all_tracks(p["tracks"])))
        self.assertIn("late", [c["id"] for c in edit.layers(p)])
        self.assertIn("late2", [c["id"] for t in g["tracks"] for c in t["clips"]])
        self.assertEqual(len({t["id"] for t in project.all_tracks(p["tracks"])}),
                         len(list(project.all_tracks(p["tracks"]))))                 # ids stay unique
        self.assertEqual(p["duration_us"], frame)


class GroupLayerTests(unittest.TestCase):
    """Groups in the layer list: opened in place, restacked inside, their mask marked."""

    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        self.p = proj()
        self.p["tracks"][1]["clips"].append(clip("c4", 0, S))
        self.p["tracks"].insert(2, {"id": "t5", "kind": "video", "name": "v5", "clips": [clip("c5", 0, S)]})
        self.g = edit.make_group(self.p, self.p, ["c4", "c5"])

    def test_restack_inside_a_group(self):
        self.assertEqual(edit.layer_parent(self.p, "c5"), self.g["id"])
        self.assertIsNone(edit.layer_parent(self.p, self.g["id"]))
        self.assertEqual([c["id"] for c in edit.layers(self.g)], ["c5", "c4"])
        outer = [t["id"] for t in self.p["tracks"]]
        edit.set_layer_order(self.p, ["c4", "c5"], self.g["id"])
        self.assertEqual([c["id"] for c in edit.layers(self.g)], ["c4", "c5"])
        self.assertEqual([t["id"] for t in self.p["tracks"]], outer)               # the level is left alone
        with self.assertRaises(edit.EditError):
            edit.set_layer_order(self.p, ["c4"], self.g["id"])

    def test_list_opens_groups(self):
        from kiasecut.ui.layers import PARENT, LayerPanel, LayerRow
        from PySide6.QtWidgets import QLabel
        panel = LayerPanel()
        panel.set_layers(self.p, set(), None)
        rows = lambda: [panel.list.item(i).data(0x0100) for i in range(panel.list.count())]
        self.assertNotIn("c5", rows())
        panel.toggle_group(self.g["id"])                                          # ▸
        self.assertEqual(rows()[rows().index(self.g["id"]) + 1:][:2], ["c5", "c4"])
        self.assertEqual(panel.list.orders()[self.g["id"]], ["c5", "c4"])
        self.assertEqual(panel.list.item(rows().index("c5")).data(PARENT), self.g["id"])
        self.assertEqual(panel.list.orders()[""], [c["id"] for c in edit.layers(self.p)])
        edit.set_group_matte(self.p, self.g["id"], on=True)                       # the bottom one is the mask
        panel.set_layers(self.p, set(), None)
        marks = lambda cid: [w.text() for w in panel.list.itemWidget(panel.list.item(rows().index(cid)))
                             .findChildren(QLabel)]
        self.assertIn("遮罩", marks("c4"))
        self.assertNotIn("遮罩", marks("c5"))
        edit.set_group_matte(self.p, self.g["id"], invert=True)
        panel.set_layers(self.p, set(), None)
        self.assertIn("反轉遮罩", marks("c4"))
        self.assertIsInstance(panel.list.itemWidget(panel.list.item(0)), LayerRow)

    def test_menu_toggles_group_matte(self):
        from types import SimpleNamespace
        from kiasecut.ui.main_window import MainWindow
        h = edit.History(self.p)
        win = SimpleNamespace(container=lambda *_: self.p, key_times=lambda ids: dict.fromkeys(ids, 0),
                              apply=lambda label, fn: h.do(label, fn))
        MainWindow.toggle_group_matte(win, [self.g["id"], "c1"])
        self.assertTrue(self.g["matte"]["on"])
        MainWindow.toggle_group_matte(win, [self.g["id"]], "invert")
        self.assertTrue(self.g["matte"]["invert"])
        MainWindow.toggle_group_matte(win, [self.g["id"]])
        self.assertFalse(edit.find(self.p, self.g["id"])[1]["matte"]["on"])

    def test_menu_has_path_operations(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QMenu
        from kiasecut.ui import layers
        from kiasecut.ui.layers import LayerPanel
        from kiasecut.ui.main_window import MainWindow
        for cid in ("c1", "c2"):
            edit.find(self.p, cid)[1]["asset"] = {"family": "rect"}          # (two shapes: something to combine)
        panel = LayerPanel()
        panel.set_layers(self.p, set(), None)
        panel.list.selectAll()
        got, shown = [], []
        panel.actionRequested.connect(got.append)
        real = layers.Menu

        def Menu(parent=None):
            m = real(parent)
            m.exec = lambda where=None: shown.append(m)
            return m
        layers.Menu = Menu
        try:
            panel._menu(None)
        finally:
            layers.Menu = real
        sub = next(a.menu() for a in shown[0].actions() if a.menu() and a.text() == "路徑運算")
        self.assertEqual(len(sub.actions()), 4)
        sub.actions()[1].trigger()
        self.assertEqual(got, ["bool:subtract"])
        calls = []
        win = SimpleNamespace(container=lambda *_: self.p, timeline=SimpleNamespace(selected_ids=set()),
                              path_boolean=lambda op, name: calls.append((op, name)))
        MainWindow.layer_action(win, "bool:subtract")
        self.assertEqual(calls, [("subtract", "差集")])

    def test_path_operation_groups_without_destroying(self):
        from types import SimpleNamespace
        from kiasecut.ui.main_window import MainWindow
        for cid in ("c1", "c2"):
            edit.find(self.p, cid)[1]["asset"] = {"family": "rect"}
        h = edit.History(self.p)
        shown = []
        win = SimpleNamespace(container=lambda *_: self.p, timeline=SimpleNamespace(
            selected_ids={"c1", "c2"}, open_groups=set(), _layout=lambda: None, update=lambda: None),
            statusBar=lambda: SimpleNamespace(showMessage=lambda *a: shown.append(a)),
            apply_root=lambda label, fn, select=None: h.do(label, fn), apply=lambda label, fn: h.do(label, fn))
        win.selected_clips_of = lambda keep: MainWindow.selected_clips_of(win, keep)
        MainWindow.path_boolean(win, "subtract", "差集")
        g = next(c for c in project.walk_clips(self.p["tracks"]) if project.is_group(c) and c["matte"].get("boolean"))
        self.assertEqual(g["matte"]["boolean"], "subtract")
        self.assertEqual({c["id"] for c in project.walk_clips(g["tracks"])}, {"c1", "c2"})      # both kept, inside
        win.timeline.selected_ids = {g["id"]}
        MainWindow.path_boolean(win, "union", "聯集")                                          # one group: its operation changes
        self.assertEqual(g["matte"]["boolean"], "union")

    def test_thumbnail(self):
        from types import SimpleNamespace
        from kiasecut import assets
        from kiasecut.ui.main_window import MainWindow
        p = proj()
        params = dict(assets.make(assets.get("shape.circle"), "#ff0000", "", 1920, 1080), w=1080, h=1080)
        c = {"id": "a1", "type": "image", "name": "圓形", "start_us": 0, "duration_us": S, "source_start_us": 0,
             "asset": params, "media": {"path": "nothere.svg", "width": 1080, "height": 1080},
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        win = SimpleNamespace(proj=p, devicePixelRatioF=lambda: 1.0, _thumb_video=lambda *a: None, layer_videos=SimpleNamespace(begin=lambda cid: None, drawn=lambda cid: None))
        level = {"width": 1920, "height": 1080, "tracks": []}
        pix = MainWindow.layer_thumb(win, c, level)
        img = pix.toImage()
        self.assertEqual((img.width(), img.height()), (46, 26))
        self.assertEqual(img.pixelColor(23, 13).name(), "#ff0000")                # the shape, in the middle
        self.assertNotEqual(img.pixelColor(2, 2).name(), "#ff0000")               # the checkerboard around it
        self.assertIs(MainWindow.layer_thumb(win, c, level), pix)                 # kept

    def test_a_changed_layers_thumbnail_is_put_off_and_node_places_do_not_change_it(self):
        from types import SimpleNamespace
        from kiasecut import assets, fx
        from kiasecut.ui.main_window import MainWindow
        p = proj()
        params = dict(assets.make(assets.get("shape.circle"), "#ff0000", "", 1920, 1080), w=1080, h=1080)
        e = fx.new_effect(fx.GRAPH, "e1")
        c = {"id": "a1", "type": "image", "name": "圓形", "start_us": 0, "duration_us": S, "source_start_us": 0,
             "asset": params, "media": {"path": "nothere.svg", "width": 1080, "height": 1080}, "effects": [e],
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        started = []
        win = SimpleNamespace(proj=p, devicePixelRatioF=lambda: 1.0, _thumb_video=lambda *a: None, layer_videos=SimpleNamespace(begin=lambda cid: None, drawn=lambda cid: None),
                              layer_thumb_timer=SimpleNamespace(start=lambda: started.append(1)))
        level = {"width": 1920, "height": 1080, "tracks": []}
        pix = MainWindow.layer_thumb(win, c, level)                              # (the first one: drawn at once)
        self.assertEqual(started, [])
        moved = json.loads(json.dumps(c))
        for node in moved["effects"][0]["graph"]["nodes"].values():             # (a node dragged in the node editor: the same picture)
            node["x"] = node.get("x", 0.0) + 300.0
        self.assertIs(MainWindow.layer_thumb(win, moved, level), pix)
        self.assertEqual(started, [])
        other = json.loads(json.dumps(c))
        other["asset"] = dict(assets.make(assets.get("shape.circle"), "#0000ff", "", 1920, 1080), w=1080, h=1080)
        self.assertIs(MainWindow.layer_thumb(win, other, level), pix)            # (changed: the old picture for now)
        self.assertEqual((started, win._layer_thumbs_due), ([1], {"a1"}))
        win._layer_thumbs_now = True                                             # (the timer's turn: draw_due_layer_thumbs)
        new = MainWindow.layer_thumb(win, other, level)
        self.assertEqual(new.toImage().pixelColor(23, 13).name(), "#0000ff")


class PreviewDropTests(unittest.TestCase):
    def test_drop_on_the_picture(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from types import SimpleNamespace
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from PySide6.QtWidgets import QApplication
        from kiasecut import library
        from kiasecut.ui.main_window import MainWindow
        from kiasecut.ui.preview import Preview
        from kiasecut.ui.timeline import MEDIA_MIME
        QApplication.instance() or QApplication([])
        p = proj()
        pv = Preview()
        pv.resize(960, 540)
        pv.set_scene(p, 0, None)
        got = []
        pv.mediaDropped.connect(lambda ids, paths, x, y, g: got.append((ids, x, y)))
        md = QMimeData()
        md.setData(MEDIA_MIME, b"m9")
        r = pv._rect()
        at = QPointF(r.x() + r.width() * 0.75, r.y() + r.height() * 0.25)       # right, up
        pv.dropEvent(QDropEvent(at, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(got[0][0], ["m9"])                                       # (any level takes a drop)
        self.assertAlmostEqual(got[0][1], 0.5, places=2)
        self.assertAlmostEqual(got[0][2], 0.5, places=2)
        h = edit.History(p)
        it = {"id": "m9", "name": "n.png", "path": "n.png", "kind": "image", "width": 10, "height": 10, "folder": None}
        win = SimpleNamespace(proj=p, layer_drop_at=None, container=lambda *_: p, editing_static=lambda: True)

        def place_media(ident, track_id, start):
            h.do("加入素材", lambda q: library.place_item(q, it, track_id or None, start))
            MainWindow._place_dropped_layers(win)
        win.place_media = place_media
        win._place_idents = lambda ids, tid, start: MainWindow._place_idents(win, ids, tid, start)
        MainWindow.layer_drop(win, ["m9"], [], 0, (got[0][1], got[0][2]))
        top = edit.layers(p)[0]
        self.assertEqual(top["media"]["path"], "n.png")                           # the top layer,
        self.assertEqual((top["transform"]["x"], top["transform"]["y"]), (got[0][1], got[0][2]))  # centred there
        self.assertEqual(len(h.undo_stack), 1)

    def test_drop_point_snaps(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from PySide6.QtWidgets import QApplication
        from kiasecut.ui.preview import Preview
        QApplication.instance() or QApplication([])
        pv = Preview()
        pv.resize(960, 540)
        pv.set_scene(proj(), 0, None)
        r = pv._rect()
        near = QPointF(r.x() + r.width() * 0.5 + 2, r.y() + r.height() * 0.5 - 2)
        for mods, snapped in ((Qt.NoModifier, True), (Qt.ControlModifier, False)):
            ev = QDropEvent(near, Qt.CopyAction, QMimeData(), Qt.LeftButton, mods)
            d, guides = pv._drop_point(ev)
            self.assertEqual((d.x() == pv.W / 2 and d.y() == pv.H / 2, len(guides) == 2), (snapped, snapped))


class GroupInspectorTests(unittest.TestCase):
    def test_invert_shows_once_the_mask_is_on(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from kiasecut.ui.inspector import Inspector
        QApplication.instance() or QApplication([])
        p = proj()
        g = edit.make_group(p, p, ["c1"])
        ins = Inspector()
        ins.resize(400, 900)
        ins.show()
        got = []
        ins.groupMatteChosen.connect(lambda ids, fields: got.append(fields))
        ins.show_clips([g], 0, 30)
        shown = lambda key: ins._group_form.isRowVisible(ins.widgets[key].parentWidget())        # (a row: the box and its ◆)
        self.assertTrue(shown("group_matte"))
        self.assertFalse(shown("group_invert"))                              # the mask is off: not offered
        self.assertFalse(shown("group_show"))
        self.assertFalse(shown("group_body"))
        edit.set_group_matte(p, g["id"], on=True)
        ins.show_clips([g], 0, 30)
        self.assertTrue(shown("group_invert"))
        self.assertFalse(ins.widgets["group_invert"].isChecked())
        self.assertTrue(ins.widgets["group_body"].isChecked())               # 顯示主體: on unless set off
        ins.widgets["group_invert"].click()
        ins.widgets["group_body"].click()
        self.assertEqual(got, [{"invert": True}, {"body": False}])


class ReplaceTests(unittest.TestCase):
    """替換素材 in the static compound editor: Alt + drop on a layer (in the list or on the
    picture); on one of several selected layers, every selected picture layer (批量替換)."""

    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        self.p = proj()
        self.p["tracks"][1]["clips"].append(clip("c4", 0, S))
        edit.set_layer_order(self.p, ["c4", "c1", "c2"])
        edit.add_text(self.p, 0, "字")

    def win(self, selected):
        from types import SimpleNamespace
        from kiasecut import library
        library.lib(self.p)["items"].append({"id": "m9", "name": "new.png", "path": "/m/new.png", "kind": "image",
                                             "width": 10, "height": 10, "folder": None})
        h = edit.History(self.p)
        clips = lambda: [c for c in project.all_clips(self.p) if c["id"] in selected]
        tl = SimpleNamespace(selected_ids=set(selected), selected_clips_primary_first=clips)
        win = SimpleNamespace(proj=self.p, timeline=tl, history=h, container=lambda *_: self.p,
                              apply_root=lambda label, fn, select=None: (h.do(label, fn), self.labels.append(label)))
        win.replace_targets = lambda cid, pic: MainWindow.replace_targets(win, cid, pic)
        self.labels = []
        return win

    def paths(self):
        return {c["id"]: (c.get("media") or {}).get("path") for c in edit.layers(self.p) if c["type"] == "image"}

    def test_batch(self):
        text = next(c["id"] for c in edit.layers(self.p) if c["type"] == "text")
        win = self.win({"c1", "c4", text})
        MainWindow.replace_source(win, "m9", "c4")                         # on a selected one: all of them
        got = self.paths()
        self.assertEqual((got["c1"], got["c4"]), ("/m/new.png", "/m/new.png"))
        self.assertEqual(got["c2"], "x.png")                                # (not selected)
        self.assertEqual(self.labels, ["替換素材（2 個）"])                # the text is left alone; one step
        win.history.undo()
        self.assertEqual(self.paths()["c1"], "x.png")

    def test_unselected_layer_alone(self):
        win = self.win({"c1", "c4"})
        MainWindow.replace_source(win, "m9", "c2")
        got = self.paths()
        self.assertEqual((got["c2"], got["c1"]), ("/m/new.png", "x.png"))

    def test_list_alt_drop(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from kiasecut.ui.layers import LayerPanel
        from kiasecut.ui.timeline import MEDIA_MIME
        panel = LayerPanel()
        panel.resize(300, 300)
        panel.show()
        panel.set_layers(self.p, {"c1", "c4"}, "c1")
        got, new = [], []
        panel.replaceDropped.connect(lambda ident, cid: got.append((ident, cid)))
        panel.mediaDropped.connect(lambda *a: new.append(a))
        lst = panel.list
        row = next(i for i in range(lst.count()) if lst.item(i).data(Qt.UserRole) == "c4")
        md = QMimeData()
        md.setData(MEDIA_MIME, b"m9")
        pos = QPointF(lst.visualItemRect(lst.item(row)).center())
        self.assertEqual(len(lst._replace_rows(QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.AltModifier))), 2)
        lst.dropEvent(QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.AltModifier))
        self.assertEqual((got, new), ([("m9", "c4")], []))
        lst.dropEvent(QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))   # no Alt: a new layer
        self.assertEqual(len(got), 1)
        self.assertEqual(len(new), 1)

    def test_preview_alt_drop(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from kiasecut.ui.preview import Preview
        from kiasecut.ui.timeline import MEDIA_MIME
        for cid, x in (("c1", -0.5), ("c4", 0.5)):
            edit.find(self.p, cid)[1]["transform"].update(scale=0.2, x=x)
        pv = Preview()
        pv.resize(960, 540)
        pv.accept_media = True
        pv.set_scene(self.p, 0, "c1", {"c1", "c4"})
        got, new = [], []
        pv.replaceDropped.connect(lambda ident, cid: got.append((ident, cid)))
        pv.mediaDropped.connect(lambda *a: new.append(a))
        md = QMimeData()
        md.setData(MEDIA_MIME, b"m9")
        r = pv._rect()
        at = QPointF(r.x() + r.width() * 0.75, r.y() + r.height() * 0.5)        # over c4
        self.assertEqual(len(pv._replace_boxes(QDropEvent(at, Qt.CopyAction, md, Qt.LeftButton, Qt.AltModifier))), 2)
        pv.dropEvent(QDropEvent(at, Qt.CopyAction, md, Qt.LeftButton, Qt.AltModifier))
        self.assertEqual((got, new), ([("m9", "c4")], []))

