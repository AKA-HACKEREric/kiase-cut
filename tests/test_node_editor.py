"""The node editor widget (ui/node_editor.py): it shows a node effect's graph and turns mouse and keys into requests."""
import copy
import os
import sys
import json
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_PREVIEW_GL", "0")           # (the tests read pixels back from the widgets: an offscreen GL widget cannot give them)
os.environ.setdefault("KIASECUT_NODE_GL", "0")
from PySide6.QtCore import QSettings  # noqa: E402
import tempfile  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())      # (the tests must not change the user's own settings)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QImage, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QTabBar  # noqa: E402

from kiasecut import assets, fx, nodegraph as ng  # noqa: E402
from kiasecut.ui import node_view  # noqa: E402
from kiasecut.ui.node_editor import NodeEditor  # noqa: E402
from kiasecut.ui.node_style import GHOST_ITEM  # noqa: E402

APP = QApplication.instance() or QApplication([])


def clip_with(graph_fn=None):
    e = fx.new_effect(fx.GRAPH, "e1")
    if graph_fn:
        graph_fn(e)
    return {"id": "c1", "type": "image", "effects": [e]}


def fx_menu_index(p, v):
    return fx.menu_index(p, v)


def fx_ghost():
    from kiasecut.ui.node_editor import GHOST
    return GHOST


NEW_SOCKET = "\0newsocket"


class ShownClipTests(unittest.TestCase):
    """The editor is shown the project's own clip. What is typed or dragged in it reaches the project through its signals
    only: written there directly, the undo history's "before" would already hold the new value."""

    def make(self):
        from kiasecut import edit, project
        p = project.new(320, 180, 30)
        p["tracks"].append({"id": "vid", "kind": "video", "name": "V", "clips": [
            {"id": "pic", "type": "image", "name": "g", "start_us": 0, "duration_us": 4_000_000, "source_start_us": 0,
             "media": {"path": "g.png", "width": 320, "height": 180},
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]})
        eid = edit.add_effect(p, "pic", fx.GRAPH)["id"]
        add = lambda node: edit.add_graph_node(p, "pic", eid, node)
        ids = {"exposure": add({"type": ng.FILTER, "ref": "builtin:nodes/exposure"}), "shape": add({"type": ng.SOURCE, "kind": "shape", "asset": {"key": next(a.key for a in assets.ASSETS if a.cat == "shape")}}),
               "curve": add({"type": ng.FILTER, "ref": "builtin:nodes/float_curve"}), "words": add({"type": ng.STRING})}
        history = edit.History(p)
        clip = lambda: edit.find(history.proj, "pic")[1]
        ed = NodeEditor()
        ed.resize(900, 500)
        ed.show()
        show = lambda: ed.show_clip(clip())
        do = lambda fn, *a: (history.do("調整", fn, *a), show())
        ed.paramEdited.connect(lambda _eid, key, v: do(edit.set_param, "pic", "fx:" + eid, key, v, 0))
        ed.placeEdited.connect(lambda _eid, nid, key, v: do(edit.set_param, "pic", f"fxsrc:{eid}:{nid}", key, v, 0))
        ed.linesEdited.connect(lambda _eid, nid, n: do(edit.set_graph_node_lines, "pic", eid, nid, n))
        show()
        APP.processEvents()
        return ed, history, (lambda: clip()["effects"][0]), ids, show

    def row(self, ed, nid, name):
        return next(r for r in ed.view.items_by_id[nid].rows if r["kind"] == "param" and r["p"].name == name)

    def check_number(self, which, name, read, scrub):
        ed, history, eff, ids, show = self.make()
        nid = ids[which]
        row = self.row(ed, nid, name)
        before = read(eff(), nid)
        if scrub:
            ed.set_number(nid, row, 0, 0.25, final=False)
            self.assertEqual(read(eff(), nid), before)                  # (only the editor and the preview follow so far)
            show()                                                      # (a tick of the playhead while it is held)
            self.assertEqual(ed.node_values(nid).get(name), 0.25)
            ed.commit_scrub()
        else:
            ed.set_number(nid, row, 0, 0.25)
        self.assertEqual(read(eff(), nid), 0.25)
        self.assertEqual(ed.node_values(nid).get(name), 0.25)
        history.undo()
        self.assertEqual(read(eff(), nid), before)
        show()
        self.assertEqual(ed.node_values(nid).get(name), before)

    def test_the_direction_of_pieces_shows_when_it_is_used(self):
        """沿線移動碎片: 方向 comes when 往哪動 is set to one direction, and is there all along while a picture says what moves."""
        from kiasecut import edit
        ed, history, eff, ids, show = self.make()
        eid = eff()["id"]
        do = lambda fn, *a: history.do("調整", fn, "pic", *(() if fn is edit.set_param else (eid,)), *a)      # noqa: E731
        do(edit.add_graph_node, {"type": ng.SOURCE, "kind": "vector", "op": "carry"})
        do(edit.add_graph_node, {"type": ng.SOURCE, "kind": "vector", "op": "line"})
        do(edit.add_graph_node, {"type": ng.SOURCE, "kind": "vector", "op": "move"})
        nodes = eff()["graph"]["nodes"]
        go, line, through = (next(n for n, d in nodes.items() if d.get("op") == op) for op in ("carry", "line", "move"))
        inp = next(n for n, d in nodes.items() if d["type"] == ng.INPUT)
        rows = lambda: {r["p"].name for r in ed.view.items_by_id[go].rows if r["kind"] == "param"}      # noqa: E731
        sock = ng.vecop_sockets(nodes[go])[1]
        do(edit.connect_graph, line, go, sock)
        show()
        self.assertNotIn("angle", rows())
        self.assertTrue({"way", "follow", "width", "soft"} <= rows())
        ed.paramEdited.emit(eid, ng.param_key(go, "way"), "單一方向")
        self.assertIn("angle", rows())
        self.assertNotIn("follow", rows())
        ed.paramEdited.emit(eid, ng.param_key(go, "way"), "沿著線")
        self.assertNotIn("angle", rows())
        do(edit.add_graph_node, {"type": ng.SOURCE, "kind": "image"})
        image = next(n for n, d in eff()["graph"]["nodes"].items() if d.get("kind") == "image")
        lines = {"way", "follow", "width", "soft"}
        for picture in (inp, ids["exposure"], image):           # (the clip's own picture, one worked out, a file)
            with self.subTest(picture):
                do(edit.connect_graph, picture, go, sock)
                show()
                self.assertIn("angle", rows())
                self.assertFalse(lines & rows())
        do(edit.set_param, f"fxsrc:{eid}:{image}", "image", "way.svg", 0)       # (another file, the graph as it was: an SVG is lines)
        self.assertEqual(eff()["sources"][image]["image"], "way.svg")
        show()
        self.assertTrue(lines <= rows())
        self.assertNotIn("angle", rows())
        do(edit.set_param, f"fxsrc:{eid}:{image}", "image", "g.png", 0)
        do(edit.connect_graph, image, through, "v1")
        do(edit.connect_graph, through, go, sock)               # (what comes out of a path node may be the picture or not: all of them)
        show()
        self.assertTrue(lines | {"angle"} <= rows())
        do(edit.connect_graph, line, go, sock)
        show()
        self.assertIn("way", rows())
        self.assertNotIn("angle", rows())

    def test_a_picture_moves_pieces_from_outside_a_group_too(self):
        for picture, said in (({"type": ng.SOURCE, "kind": "image"}, "picture"), ({"type": ng.SOURCE, "kind": "vector", "op": "line"}, None)):
            g = {"nodes": {"a": picture, "b": {"type": ng.SOURCE, "kind": "vector", "op": "carry"}}, "links": []}
            g["links"].append({"from": "a", "to": "b", "socket": ng.vecop_sockets(g["nodes"]["b"])[1]})
            self.assertEqual(ng.carried_by(g).get("b"), said)
            ng.make_group(g, ["b"])
            self.assertTrue(any(n["type"] == ng.GROUP for n in g["nodes"].values()))
            self.assertEqual(ng.carried_by(g).get("b"), said)

    def test_a_number_typed_or_dragged_can_be_undone(self):
        read = lambda e, nid: e["params"][nid + ".exposure"]
        for scrub in (False, True):
            self.check_number("exposure", "exposure", read, scrub)

    def test_where_a_node_sits_can_be_undone(self):
        read = lambda e, nid: e["sources"][nid]["cx"]
        for scrub in (False, True):
            self.check_number("shape", "cx", read, scrub)

    def test_a_curve_dragged_in_its_node_can_be_undone(self):
        ed, history, eff, ids, _show = self.make()
        nid = ids["curve"]
        q = next(q for q in ng.node_def(eff()["graph"]["nodes"][nid]).params if q.type == "curve")
        key = ng.param_key(nid, q.name)
        before = copy.deepcopy(eff()["params"][key])
        keys = [[0.0, 0.2, -0.1, 0.0, 0.1, 0.0], [1.0, 0.8, -0.1, 0.0, 0.1, 0.0]]
        ed.curve_live(nid, q, keys)
        self.assertEqual(eff()["params"][key], before)
        self.assertEqual(ed.node_values(nid).get(q.name), keys)
        ed.curve_done(nid, q, keys)
        changed = copy.deepcopy(eff()["params"][key])
        self.assertNotEqual(changed, before)
        history.undo()
        self.assertEqual(eff()["params"][key], before)

    def test_a_words_box_dragged_taller_can_be_undone(self):
        from types import SimpleNamespace
        from kiasecut.ui.node_editor import ROW
        ed, history, eff, ids, _show = self.make()
        nid = ids["words"]
        item = ed.view.items_by_id[nid]
        item.grip = {"y0": 0.0, "lines": item.lines(), "now": item.lines()}
        item.mouseMoveEvent(SimpleNamespace(scenePos=lambda: QPointF(0.0, 3 * ROW)))
        self.assertEqual((item.lines(), eff()["graph"]["nodes"][nid].get("lines")), (4, None))
        item.mouseReleaseEvent(None)
        self.assertEqual(eff()["graph"]["nodes"][nid]["lines"], 4)
        history.undo()
        self.assertIsNone(eff()["graph"]["nodes"][nid].get("lines"))

    def test_an_opened_panel_is_still_kept_in_the_project(self):
        ed, _history, eff, ids, _show = self.make()
        ed.set_panel_opened(ids["shape"], "位置", False)
        self.assertFalse(eff()["graph"]["nodes"][ids["shape"]]["open"]["位置"])
        self.assertFalse(ed.panel_opened(ids["shape"], "位置", True))

    def test_a_collapsed_node_keeps_its_outputs_and_the_inputs_a_link_feeds(self):
        ed, _history, eff, ids, _show = self.make()
        nid = ids["exposure"]
        item = ed.view.items_by_id[nid]
        full = [(r["kind"], r["socket"]) for r in item.rows]
        h = item.h
        ed.select(nid)
        ed.collapse_selected()
        item = ed.view.items_by_id[nid]
        self.assertTrue(eff()["graph"]["nodes"][nid]["collapsed"])        # (kept in the node, saved with the project)
        self.assertEqual([(r["kind"], r["socket"]) for r in item.rows], [("out", None), ("image", "src")])
        self.assertLess(item.h, h)
        self.assertEqual([r["y"] for r in item.rows], sorted({r["y"] for r in item.rows}))
        ed.select(nid)
        ed.collapse_selected()
        item = ed.view.items_by_id[nid]
        self.assertNotIn("collapsed", eff()["graph"]["nodes"][nid])
        self.assertEqual([(r["kind"], r["socket"]) for r in item.rows], full)
        self.assertEqual(item.h, h)

    def test_a_node_starts_open_when_it_is_added(self):
        from kiasecut import edit, project
        p = project.new(320, 180, 30)
        p["tracks"].append({"id": "vid", "kind": "video", "name": "V", "clips": [
            {"id": "pic", "type": "image", "name": "g", "start_us": 0, "duration_us": 4_000_000, "source_start_us": 0,
             "media": {"path": "g.png", "width": 320, "height": 180},
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]})
        eid = edit.add_effect(p, "pic", fx.GRAPH)["id"]
        long = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": "builtin:nodes/map_range"})
        short = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": "builtin:nodes/exposure"})
        nodes = edit.find(p, "pic")[1]["effects"][0]["graph"]["nodes"]
        self.assertNotIn("collapsed", nodes[long])                # (long ones started folded for a while: they looked broken)
        self.assertNotIn("collapsed", nodes[short])

    def test_a_folded_effect_can_be_linked(self):
        def build(e):
            for ref in ("builtin:blender_lens_distortion", "builtin:nodes/map_range"):
                ng.add_node(e["graph"], {"type": ng.FILTER, "ref": ref, "collapsed": True}, 0, 0, base=ref[-5:])
        ed = NodeEditorTests.make(self, build)
        for nid in [i for i, n in ed.graph["nodes"].items() if n.get("collapsed")]:
            item = ed.view.items_by_id[nid]
            self.assertEqual([r["socket"] for r in item.rows if r["kind"] != "out"], ["src"], nid)
            self.assertTrue(0 < item.input_pos("src").y() - item.scenePos().y() < item.h)

    def test_no_folded_node_loses_a_main_input(self):
        ids = {}

        def build(e):
            files = sorted(f[:-5] for f in os.listdir(os.path.join(fx.PKG, "nodes")) if f.endswith(".glsl") and not f.startswith("_"))
            nodes = [{"type": ng.FILTER, "ref": r} for r in dict.fromkeys([*fx.builtin_refs(nodes=True), *("builtin:nodes/" + f for f in files)])]
            nodes += [{"type": ng.SOURCE, "kind": k} for k in ("text", "waveform", "spectrum", "spectrumdata")]
            nodes += [{"type": ng.SOURCE, "kind": "shape", "asset": {"key": "shape.rect", "family": "rectangle"}}]
            for n in nodes:
                ids[n.get("ref") or n["kind"]] = ng.add_node(e["graph"], n, 0, 0)
            e["params"].update(ng.default_params(e["graph"]))
        ed = NodeEditorTests.make(self, build)
        rows = lambda name: ed.view.items_by_id[ids[name]].rows                                     # noqa: E731
        pictures = {n: {r["socket"] for r in rows(n) if r["kind"] == "image" and r["socket"] not in (None, GHOST_ITEM)} for n in ids}
        for n in ids.values():
            ed.graph["nodes"][n]["collapsed"] = True
        ed.rebuild()
        for n in ids:
            self.assertLessEqual(pictures[n], {r["socket"] for r in rows(n)}, n)
        kept = lambda name: [r["shown"] for r in rows(name) if r["socket"]]                          # noqa: E731
        self.assertEqual(kept("builtin:nodes/mix"), ["A", "B"])
        self.assertEqual(kept("builtin:nodes/combine_xyz"), ["X", "Y", "Z"])
        self.assertEqual((kept("waveform"), kept("text")), (["聲音"], ["文字"]))
        self.assertEqual(kept("builtin:nodes/tex_noise"), ["向量"])                                   # (its settings are folded away)

    def test_the_triangle_folds_and_unfolds(self):
        ed = NodeEditorTests.make(self, lambda e: ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 0, 200, base="a"))
        nid, v = next(i for i in ed.graph["nodes"] if i.startswith("a")), ed.view
        v.fit()
        folded = lambda: bool(ed.graph["nodes"][nid].get("collapsed"))                               # noqa: E731
        at = lambda x, y: v.mapFromScene(v.items_by_id[nid].mapToScene(QPointF(x, y)))               # noqa: E731
        click = lambda x, y, fn=QTest.mouseClick: (fn(v.viewport(), Qt.LeftButton, Qt.NoModifier, at(x, y)), QTest.qWait(30))            # noqa: E731
        click(100, 12)                                                       # (the name: selected only)
        self.assertFalse(folded())
        click(12, 12)
        self.assertTrue(folded())
        QTest.qWait(QApplication.doubleClickInterval() + 50)
        click(12, 12)
        self.assertFalse(folded())
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, at(12, 12))           # quickly again (Qt says double click), then no name to type
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, at(12, 12))
        click(12, 12, QTest.mouseDClick)
        self.assertIsNone(ed.edit_proxy)

    def test_a_collapsed_node_still_shows_a_linked_input(self):
        def build(e):
            a = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 0, 0, base="a")
            b = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 300, 0, base="b")
            ng.connect(e["graph"], a, b, "src")
            e["graph"]["nodes"][b]["collapsed"] = True
        ed = NodeEditorTests.make(self, build)
        nid = next(i for i in ed.graph["nodes"] if i.startswith("b"))
        item = ed.view.items_by_id[nid]
        self.assertEqual([r["kind"] for r in item.rows], ["out", "image"])
        self.assertEqual(item.rows[1]["socket"], "src")
        self.assertTrue(0 < item.input_pos("src").y() < item.h)         # (its link still ends on the row)


class NodeEditorTests(unittest.TestCase):
    def make(self, graph_fn=None):
        ed = NodeEditor()
        ed.resize(900, 500)
        ed.show()
        ed.show_clip(clip_with(graph_fn))
        APP.processEvents()
        return ed

    def test_moving_a_node_draws_only_its_own_links_again(self):
        def build(e):
            a = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 0, 0, base="a")
            b = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 300, 0, base="b")
            c = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 600, 0, base="c")
            ng.connect(e["graph"], a, b, "src")
            ng.connect(e["graph"], b, c, "src")
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        v = ed.view
        far = next(l for l in v.link_items if l[2] == "c1")[0]
        before = far.path().currentPosition()
        v.items_by_id["a1"].setPos(0, 200)
        near = next(l for l in v.link_items if l[1] == "a1")[0]
        self.assertAlmostEqual(near.path().elementAt(0).y, v.items_by_id["a1"].output_pos().y(), places=3)
        self.assertEqual(far.path().currentPosition(), before)
        v.items_by_id["c1"].setPos(600, 100)                    # (the link into it follows)
        self.assertAlmostEqual(far.path().currentPosition().y(), v.items_by_id["c1"].input_pos("src").y(), places=3)

    def test_a_particle_node_starts_with_a_setting_and_draws_without_an_input(self):
        from kiasecut import edit, assets, nodemenu
        self.assertIn(nodemenu.PARTICLES, nodemenu.INPUT)
        values = assets.particle_values("sparks")
        self.assertEqual((values["origin_y"], values["count"]), (0.6, 0))
        self.assertEqual(values["speed"], 500.0 * 3)                           # (px of a 1080-high canvas)
        proj = {"tracks": [{"id": "t", "kind": "video", "clips": [clip_with()]}]}
        proj = edit.find(proj, "c1") and proj
        e = proj["tracks"][0]["clips"][0]["effects"][0]
        nid = edit.add_graph_node(proj, "c1", "e1", {"type": ng.FILTER, "ref": "builtin:particle_system", "set": values}, 0, 0)
        self.assertEqual(e["params"][nid + ".origin_y"], 0.6)
        self.assertEqual(e["params"][nid + ".look"], "線條")
        self.assertEqual(e["params"][nid + ".colors"], values["colors"])
        self.assertEqual(e["params"][nid + ".count"], 0)

    def test_a_vector_node_shows_its_own_fields(self):
        """縮放 / 移動（矢量） have vec2 fields: they showed no value, and drawing the node threw (a blank editor)."""
        def build(e):
            for op in ("scale", "move", "rotate"):
                ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": ng.VECTOR, "op": op}, 0, 0)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        nid = next(n for n, d in ed.graph["nodes"].items() if d.get("op") == "scale")
        self.assertEqual(list(ed.node_values(nid).get("factor")), [1.0, 1.0])
        ed.view.viewport().grab()                               # (draws every node)

    def test_the_parameter_panel_survives_a_number_finished_with_enter(self):
        """The panel is rebuilt by the edit while the number is still in its own key event (a segfault)."""
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QDoubleSpinBox
        from kiasecut.ui.node_editor import ParamPanel
        panel = ParamPanel()
        panel.resize(300, 400)
        panel.show()
        state = [{"name": "a", "label": "A", "type": "float", "lo": 0.0, "hi": 1.0, "default": 0.5},
                 {"name": "b", "label": "B", "type": "vec2", "lo": 0.0, "hi": 1.0, "default": [1.0, 1.0]}]
        panel.fill(state)
        panel.edited.connect(lambda name, ch: ([x.update(ch) for x in state if x["name"] == name], panel.fill(json.loads(json.dumps(state)))))
        for i in (2, 3):                                    # (the float's 預設, the vector's X)
            sp = panel.findChildren(QDoubleSpinBox)[i]
            sp.setFocus()
            sp.selectAll()
            QTest.keyClicks(sp, "0.25")
            QTest.keyClick(sp, Qt.Key_Return)
            APP.processEvents()
        self.assertEqual((state[0]["default"], state[1]["default"][0]), (0.25, 0.25))

    def test_a_view_zoomed_out_past_the_limit_zooms_back(self):
        ed = self.make()
        v = ed.view
        v.resetTransform()
        v.scale(0.04, 0.04)                                     # (a saved view, or 全部顯示 of a very wide graph)
        v.zoom_by(1.15, QPoint(100, 100))
        self.assertGreater(v.transform().m11(), 0.04)           # in: allowed
        v.zoom_by(1 / 1.15, QPoint(100, 100))
        at = v.transform().m11()
        v.zoom_by(1 / 1.15, QPoint(100, 100))
        self.assertAlmostEqual(v.transform().m11(), at)         # out: below the limit already, stays

    def test_a_far_away_node_is_drawn_as_a_box(self):
        ed = self.make(lambda e: ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 0, 0, base="a"))
        v = ed.view
        v.scale(0.1, 0.1)
        img = QImage(v.viewport().size(), QImage.Format_ARGB32)
        img.fill(QColor("black"))
        from PySide6.QtGui import QPainter
        p = QPainter(img)
        v.render(p)
        p.end()
        self.assertIsNotNone(v.items_by_id["a1"])

    def test_a_words_box_is_as_tall_as_it_was_dragged_to_and_shows_a_line_each(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.STRING, "value": "one\ntwo\nthree"}, 0, 150, base="s")
            nid = ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": "text"}, 0, 400, base="x")
            e.setdefault("sources", {})[nid] = {"kind": "text", "content": "a\nb\nc\nd", "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        row = lambda nid, kind: next(r for r in ed.view.items_by_id[nid].rows if r["kind"] == kind)
        self.assertEqual(row("s1", "string")["h"], 22.0)                         # (one line tall: the lines after a ⏎)
        self.assertEqual(row("x1", "text")["h"], 22.0)
        self.assertFalse([r for r in ed.view.items_by_id["s1"].rows if r["kind"] == "panel"])
        got = []
        ed.linesEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["s1"]
        r = row("s1", "string")
        box = it.field_rect(r)
        grip = it.mapToScene(box.right() - 4, box.bottom() - 4)
        v = ed.view
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(grip))
        QTest.mouseMove(v.viewport(), v.mapFromScene(grip + QPointF(0, 2.2 * 22)))
        self.assertEqual(row("s1", "string")["h"], 66.0)                         # (it follows the drag, a line at a time)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(grip + QPointF(0, 2.2 * 22)))
        self.assertEqual(got, [("e1", "s1", 3)])
        ed.graph["nodes"]["x1"]["lines"] = 4                                      # (as a node that was saved so)
        ed.rebuild()
        APP.processEvents()
        self.assertEqual(row("x1", "text")["h"], 88.0)
        self.assertGreater(ed.view.items_by_id["x1"].field_rect(row("x1", "text")).height(), 80)

    def test_words_are_typed_right_in_the_node(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.STRING, "value": "hello"}, 0, 150, base="s")
        ed = self.make(build)
        got = []
        ed.stringEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["s1"]
        r = next(r for r in it.rows if r["kind"] == "string")
        ed.field_clicked(it, r, 0, QPointF(0, 0))
        self.assertIsNotNone(ed.edit_proxy)                                       # (a box in the node, not a window)
        box = ed.edit_proxy.widget()
        self.assertEqual(box.toPlainText(), "hello")
        box.setPlainText("你好\n世界")
        QTest.keyClick(box, Qt.Key_Return)
        self.assertEqual(got, [("e1", "s1", "你好\n世界")])
        self.assertIsNone(ed.edit_proxy)
        ed.field_clicked(it, r, 0, QPointF(0, 0))
        ed.edit_proxy.widget().setPlainText("nope")
        QTest.keyClick(ed.edit_proxy.widget(), Qt.Key_Escape)
        self.assertEqual(len(got), 1)                                             # (Esc: not kept)

    def test_a_font_is_picked_from_a_list_in_the_node(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FONT, "value": ""}, 0, 150, base="f")
        ed = self.make(build)
        ed.fonts = [{"name": "甲", "path": "/a.ttf"}, {"name": "乙", "path": "/b.ttf"}]
        got = []
        ed.fontEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["f1"]
        r = next(r for r in it.rows if r["kind"] == "fontvalue")
        ed.field_clicked(it, r, 0, QPointF(0, 0))
        pop = ed.font_popup
        self.assertEqual([pop.list.item(i).text() for i in range(pop.list.count())][:2], ["甲", "乙"])
        pop.search.setText("乙")                                                   # (the search narrows the list)
        self.assertEqual(pop.list.count(), 1)
        pop.pick(0)
        self.assertEqual(got, [("e1", "f1", "/b.ttf")])

    def test_the_font_list_stays_inside_the_node_editor(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FONT, "value": ""}, 0, 150, base="f")
        ed = self.make(build)
        ed.resize(500, 260)
        ed.fonts = [{"name": "字體%d" % i, "path": "/f%d.ttf" % i} for i in range(300)]
        it = ed.view.items_by_id["f1"]
        r = next(r for r in it.rows if r["kind"] == "fontvalue")
        ed.view.centerOn(it)                                                       # (the node is on show, as when it is clicked)
        ed.field_clicked(it, r, 0, QPointF(0, 0))
        pop = ed.font_popup
        vp = ed.view.viewport()
        view_box = vp.rect().translated(vp.mapToGlobal(vp.rect().topLeft()))
        self.assertLessEqual(pop.height(), view_box.height())
        top = pop.mapToGlobal(pop.rect().topLeft()).y()                           # (it opens in the window: its own y is in the window)
        self.assertGreaterEqual(top, view_box.top())
        self.assertLessEqual(top + pop.height(), view_box.bottom() + 1)
        pop.close()                                                                # (an open list takes the next click: it only closes it)

    def test_shows_nothing_without_a_node_effect(self):
        ed = NodeEditor()
        ed.show_clip({"id": "c", "type": "image", "effects": []})
        self.assertTrue(ed.view.isHidden())
        self.assertIsNone(ed.eid)

    def test_draws_nodes_and_links(self):
        ed = self.make()
        self.assertEqual(set(ed.view.items_by_id), {"input", "output"})
        self.assertEqual(len(ed.view.link_items), 1)

    def test_fullscreen_button_requests_the_toggle(self):
        ed = self.make()
        got = []
        ed.fullscreenRequested.connect(lambda: got.append(True))
        ed.fullscreen_btn.click()
        self.assertEqual(got, [True])
        ed.set_fullscreen_mode(True)
        self.assertEqual(ed.fullscreen_btn.text(), "返回原本版面 (Ctrl+Space)")

    def test_preview_backdrop_zoom_and_visibility(self):
        ed = self.make()
        self.assertFalse(ed.view.backdrop_visible)                        # (off until 背景預覽 is pressed)
        ed.backdrop_btn.setChecked(True)
        image = QImage(320, 180, QImage.Format_ARGB32_Premultiplied)
        ed.view.set_backdrop(image)
        self.assertIs(ed.view.backdrop, image)
        self.assertTrue(ed.view.backdrop_visible)
        start = ed.view.backdrop_zoom
        QTest.keyClick(ed.view, Qt.Key_V)
        self.assertAlmostEqual(ed.view.backdrop_zoom, start / 1.2)
        QTest.keyClick(ed.view, Qt.Key_V, Qt.AltModifier)
        self.assertAlmostEqual(ed.view.backdrop_zoom, start)
        self.assertTrue(ed.view.claims(Qt.Key_V, Qt.NoModifier))
        self.assertTrue(ed.view.claims(Qt.Key_V, Qt.AltModifier))
        ed.backdrop_btn.setChecked(False)
        self.assertFalse(ed.view.backdrop_visible)

    def test_buttons_for_the_backdrop_and_for_deleting(self):
        ed = self.make()
        self.assertFalse(ed.backdrop_pan_btn.isEnabled())
        ed.backdrop_btn.setChecked(True)
        self.assertTrue(ed.backdrop_zoom_btn.isEnabled())
        v = ed.view
        start, off = v.backdrop_zoom, QPointF(v.backdrop_offset)
        ed.backdrop_zoom_btn.moved(0, -20)                        # (dragged up: in)
        self.assertGreater(v.backdrop_zoom, start)
        ed.backdrop_pan_btn.moved(12, 7)
        self.assertEqual(v.backdrop_offset, off + QPointF(12, 7))

    def test_the_delete_button_removes_the_selected_nodes(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
        ed = self.make(build)
        removed = []
        ed.removeRequested.connect(lambda *a: removed.append(a))
        ed.select("math1")
        ed.delete_btn.click()
        self.assertEqual(removed, [("e1", ["math1"])])

    def test_alt_middle_drag_moves_only_the_preview_backdrop(self):
        ed = self.make()
        ed.backdrop_btn.setChecked(True)
        v = ed.view
        start = QPoint(80, 80)
        end = QPoint(110, 95)
        scroll = (v.horizontalScrollBar().value(), v.verticalScrollBar().value())
        QTest.mousePress(v.viewport(), Qt.MiddleButton, Qt.AltModifier, start)
        QTest.mouseMove(v.viewport(), end)
        QTest.mouseRelease(v.viewport(), Qt.MiddleButton, Qt.AltModifier, end)
        self.assertEqual(v.backdrop_offset, QPointF(30, 15))
        self.assertEqual((v.horizontalScrollBar().value(), v.verticalScrollBar().value()), scroll)

    def test_alt_middle_drag_reaches_the_view_through_the_middle_drag_watcher(self):
        from kiasecut.ui import middledrag
        middledrag.install()
        ed = self.make()
        v = ed.view
        QTest.mousePress(v.viewport(), Qt.MiddleButton, Qt.AltModifier, QPoint(80, 80))
        QTest.mouseMove(v.viewport(), QPoint(110, 95))
        QTest.mouseRelease(v.viewport(), Qt.MiddleButton, Qt.AltModifier, QPoint(110, 95))
        self.assertEqual(v.backdrop_offset, QPointF(30, 15))

    def test_the_preview_backdrop_is_opaque_and_over_the_grid(self):
        ed = self.make()
        ed.backdrop_btn.setChecked(True)
        v = ed.view
        image = QImage(320, 180, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(200, 60, 60))
        v.fit()
        v.set_backdrop(image)
        APP.processEvents()
        shot = v.viewport().grab().toImage()
        size = v.backdrop_size()
        y = round(v.viewport().height() / 2 + size.height() / 2 - 3)         # (a strip near the picture's foot, off the nodes)
        x0 = round(v.viewport().width() / 2 - size.width() / 2) + 4
        strip = {shot.pixelColor(x, y).getRgb()[:3] for x in range(x0, x0 + 60)}
        self.assertEqual(strip, {(200, 60, 60)})

    def test_the_preview_asks_for_frames_as_wide_as_it_shows_them(self):
        ed = self.make()
        ed.backdrop_btn.setChecked(True)
        got = []
        ed.view.backdropWidth.connect(got.append)
        image = QImage(320, 180, QImage.Format_ARGB32_Premultiplied)
        ed.view.set_backdrop(image)
        size = ed.view.backdrop_size()
        self.assertEqual(got[-1], round(size.width() * ed.view.devicePixelRatioF()))
        ed.resize(600, 400)
        APP.processEvents()
        self.assertEqual(got[-1], round(ed.view.backdrop_size().width() * ed.view.devicePixelRatioF()))
        ed.backdrop_btn.setChecked(False)
        self.assertEqual(got[-1], 0)

    def drag(self, ed, a, b):
        v = ed.view
        pa = v.mapFromScene(a)
        pb = v.mapFromScene(b)
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, pa)
        QTest.mouseMove(v.viewport(), pb)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, pb)

    def test_drag_between_sockets_connects(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/mix"}, 0, 150)
        ed = self.make(build)
        got = []
        ed.connectRequested.connect(lambda *a: got.append(a))
        mix = ed.view.items_by_id["mix1"]
        self.drag(ed, ed.view.items_by_id["input"].output_pos(), mix.input_pos("b"))
        self.assertEqual(got, [("e1", "input", "mix1", "b", "")])

    def test_a_link_picked_up_from_an_input_and_dropped_on_another_moves(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/mix"}, 0, 150)
        ed = self.make(build)
        moved, plain = [], []
        ed.relinkRequested.connect(lambda *a: moved.append(a))
        ed.connectRequested.connect(lambda *a: plain.append(a))
        v = ed.view
        self.drag(ed, v.items_by_id["output"].input_pos("src"), v.items_by_id["mix1"].input_pos("b"))
        self.assertEqual(moved, [("e1", "input", "mix1", "b", "", "output", "src")])
        self.assertEqual(plain, [])                                          # (not a second link beside the old one)
        self.drag(ed, v.items_by_id["input"].output_pos(), v.items_by_id["mix1"].input_pos("b"))   # (a new link from an output stays a plain connect)
        self.assertEqual(len(plain), 1)

    def test_relink_graph_frees_the_old_place_and_fills_the_new_one(self):
        from kiasecut import edit, project
        p = project.new(320, 180, 30)
        p["tracks"].append({"id": "vid", "kind": "video", "name": "V", "clips": [
            {"id": "pic", "type": "image", "name": "g", "start_us": 0, "duration_us": 4_000_000, "source_start_us": 0,
             "media": {"path": "g.png", "width": 320, "height": 180},
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]})
        eid = edit.add_effect(p, "pic", fx.GRAPH)["id"]
        mix = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": "builtin:nodes/mix"})
        edit.connect_graph(p, "pic", eid, "input", "output", "src")
        edit.relink_graph(p, "pic", eid, "input", mix, "b", "", "output", "src")
        links = {(l["from"], l["to"], l["socket"]) for l in edit.find(p, "pic")[1]["effects"][0]["graph"]["links"]}
        self.assertEqual(links, {("input", mix, "b")})

    def test_a_picked_up_link_dropped_on_its_own_socket_changes_nothing(self):
        ed = self.make()
        got = []
        for sig in (ed.relinkRequested, ed.connectRequested, ed.disconnectRequested):
            sig.connect(lambda *a: got.append(a))
        a = ed.view.items_by_id["output"].input_pos("src")
        self.drag(ed, a, a)
        self.assertEqual(got, [])

    def test_the_menu_constant_shows_the_options_of_the_menu_it_is_linked_into(self):
        def build(e):
            g = e["graph"]
            m = ng.add_node(g, {"type": ng.FILTER, "ref": ng.MENU_REF}, 0, 150)
            mix = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/mix"}, 300, 150)
            e["params"].update(ng.default_params(g))
            self.blend = next(q for q in fx.for_node(g["nodes"][mix]).params if q.name == "blend")
            ng.connect(g, m, mix, "param:blend")
        ed = self.make(build)
        row = next(r for r in ed.view.items_by_id["menu1"].rows if r["kind"] == "param")
        self.assertEqual(row["p"].items, list(self.blend.items))
        self.assertEqual(row["p"].default, self.blend.items[0])
        ng.disconnect(ed.graph, "mix1", "param:blend")                         # (undefined again: the eight blank options)
        self.assertEqual(len(ng.param_of(ed.graph, "menu1", "param:choice").items), 8)

    def test_the_curve_constant_has_its_curve_plot_and_its_socket_goes_into_a_curve(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": ng.CURVE_REF}, 0, 150)
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/float_curve"}, 300, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        c = ed.view.items_by_id["curve1"]
        self.assertTrue(any(r["kind"] == "plot" for r in c.rows))
        got = []
        ed.connectRequested.connect(lambda *a: got.append(a))
        self.drag(ed, c.output_pos(), ed.view.items_by_id["float_curve1"].input_pos("param:curve"))
        self.assertEqual([g[3] for g in got], ["param:curve"])

    def test_a_value_node_is_dragged_onto_where_a_text_sits_and_its_size(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/value"}, 0, 150)
            t = ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": "text"}, 300, 150, base="t")
            e.setdefault("sources", {})[t] = {"kind": "text", "content": "x", "cx": 0.0, "cy": 0.0, "rotation": 0.0}
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.connectRequested.connect(lambda *a: got.append(a))
        value = ed.view.items_by_id["value1"]
        text = ed.view.items_by_id["t1"]
        for sock in ("param:cy", "param:cx", "param:rotation", "param:size"):
            self.assertIn(sock, [s for s, _ in text.sockets()], sock)
            self.drag(ed, value.output_pos(), text.input_pos(sock))
        self.assertEqual([g[3] for g in got], ["param:cy", "param:cx", "param:rotation", "param:size"])
        for g in got:                                                         # (and the graph takes each)
            ng.connect(ed.graph, g[1], g[2], g[3], g[4])

    def test_a_dragged_link_jumps_onto_a_near_socket_and_is_thicker_than_the_placed_ones(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/mix"}, 0, 150)
        ed = self.make(build)
        v = ed.view
        got = []
        ed.connectRequested.connect(lambda *a: got.append(a))
        mix = v.items_by_id["mix1"]
        target = mix.input_pos("b")
        near = target + QPointF(-20 / v.transform().m11(), 0)                 # (beyond the socket's own size, within the snap range)
        self.assertIsNone(v.socket_at(near))
        pa, pb = v.mapFromScene(v.items_by_id["input"].output_pos()), v.mapFromScene(near)
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, pa)
        QTest.mouseMove(v.viewport(), pb)
        ln = v.rubber[0]
        self.assertGreater(ln.pen().widthF(), v.link_items[0][0].pen().widthF())
        self.assertAlmostEqual((ln.path().currentPosition() - target).manhattanLength(), 0, delta=0.5)   # (its end is on the socket)
        self.assertIsNotNone(v.snap_ring)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, pb)
        self.assertEqual(got, [("e1", "input", "mix1", "b", "")])
        self.assertIsNone(v.snap_ring)
        ed.add_menu = lambda *a, **k: None                                   # (let go in the empty it asks for a node: not here)
        self.drag(ed, v.items_by_id["input"].output_pos(), target + QPointF(-200, 0))   # (far from every socket: no link)
        self.assertEqual(len(got), 1)

    def test_a_picked_up_link_is_the_one_dragged_not_a_second_beside_it(self):
        ed = self.make()
        v = ed.view
        out = v.items_by_id["output"]
        placed = [l for l, _a, b, sk, _o in v.link_items if (b, sk) == ("output", "src")]
        self.assertTrue(placed and all(l.isVisible() for l in placed))
        a = out.input_pos("src")
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(a))
        QTest.mouseMove(v.viewport(), v.mapFromScene(a + QPointF(-60, 80)))
        self.assertFalse(any(l.isVisible() for l in placed))                   # (it left the socket)
        ed.add_menu = lambda *a, **k: None
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(a))   # (back on its own socket: it stays)
        self.assertTrue(all(l.isVisible() for l in placed))

    def test_links_are_coloured_by_their_sockets_with_a_gradient_between_types(self):
        from kiasecut.ui import node_editor as ne
        def build(e):
            m = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/clamp"}, 300, 150, base="math")
            r = ng.add_node(e["graph"], {"type": ng.REROUTE}, 150, 150)
            ng.connect(e["graph"], "input", r, "src")
            ng.connect(e["graph"], r, m, "src")         # (限制: a number socket that keeps its own colour - 數學's takes the picture's)
        ed = self.make(build)
        v = ed.view
        r = next(i for i in v.items_by_id.values() if isinstance(i, ne.RerouteItem))
        self.assertEqual(r.colour, ne.SOCKET_COLORS["image"])                    # (a reroute takes what feeds it)
        cols = {(a, b): ln.cols for ln, a, b, sock, out in v.link_items}
        self.assertEqual(cols[("input", r.nid)], (ne.SOCKET_COLORS["image"],) * 2)
        self.assertEqual(cols[(r.nid, "math1")], (ne.SOCKET_COLORS["image"], ne.SOCKET_COLORS["float"]))   # (a picture into a number: from one to the other)
        ln = next(ln for ln, a, b, *_ in v.link_items if b == "math1")
        brush = ln.pen().brush()
        self.assertEqual(brush.style(), Qt.LinearGradientPattern)
        self.assertEqual(brush.gradient().stops()[0][1].name(), ne.SOCKET_COLORS["image"])
        self.assertEqual(brush.gradient().stops()[-1][1].name(), ne.SOCKET_COLORS["float"])

    def test_each_kind_of_value_has_its_own_socket_colour(self):
        from kiasecut.ui import node_editor as ne
        kinds = ("float", "int", "bool", "color", "vec3", "menu", "curve")
        colours = [ne.type_color(t) for t in kinds]
        self.assertEqual(len(set(colours)), len(kinds))
        self.assertEqual(ne.type_color("vec2"), ne.type_color("vec3"))
        self.assertNotIn(ne.type_color("bool"), (ne.SOCKET_COLORS["image"], ne.SOCKET_COLORS["string"], ne.SOCKET_COLORS["font"]))

    def test_nodes_that_carry_values_say_so_in_their_sockets(self):
        from kiasecut import fx
        from kiasecut.ui import node_editor as ne
        for ref in ne.node_refs():
            d = fx.get(ref)
            self.assertIsNone(d.error, ref)
            for (way, name), kind in d.socket_types.items():
                self.assertIn(kind, fx.SOCKET_TYPES, ref)
                known = ["src"] + [n for n, _ in d.inputs] if way == "in" else [""] + [n for n, _ in d.outputs]
                self.assertIn(name, known, f"{ref}: @socket {way} {name}")
                if way == "out" and d.outputs and all(n for n, _ in d.outputs):     # (an @output - is the unnamed one among named ones: 隨機值)
                    self.assertNotEqual(name, "", ref)
        sep, comb = fx.get("builtin:nodes/separate_xyz"), fx.get("builtin:nodes/combine_xyz")
        self.assertEqual(sep.socket_type("in", "src"), "vector")
        self.assertEqual(sep.src_label, "向量")                                  # (not 圖像)
        self.assertEqual([sep.socket_type("out", n) for n in "xyz"], ["float"] * 3)
        self.assertEqual((comb.socket_type("out", ""), comb.out_label), ("vector", "向量"))
        self.assertEqual(fx.get("builtin:nodes/value").out_label, "數值")
        self.assertEqual(fx.get("builtin:mix").socket_type("out", ""), "image")    # (a picture stays one)

    def test_the_feeding_menu_starts_with_the_constant_that_fits_with_its_value(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
        ed = self.make(build)
        shown = []
        ed.popup = lambda menu, pos: shown.append([x.text() for x in menu.actions()])
        ed.add_menu(QPointF(0, 0), QPoint(0, 0), feed=("math1", "b"))
        self.assertEqual(shown[-1][2], "常數（保留目前的值）")                    # (after the search box and its list of matches)

    def test_picking_up_a_link_and_dropping_it_nowhere_unlinks(self):
        ed = self.make()
        got = []
        ed.disconnectRequested.connect(lambda *a: got.append(a))
        out = ed.view.items_by_id["output"]
        self.drag(ed, out.input_pos("src"), out.input_pos("src") + QPointF(-30, 200))
        self.assertEqual(got, [("e1", "output", "src")])

    def test_esc_cancels_a_dragged_link_and_nothing_is_asked(self):
        ed = self.make()
        v = ed.view
        got = []
        for sig in (ed.disconnectRequested, ed.connectRequested):
            sig.connect(lambda *a: got.append(a))
        ed.add_menu = lambda *a, **k: None
        out = v.items_by_id["output"]
        placed = [l for l, _a, b, sk, _o in v.link_items if (b, sk) == ("output", "src")]
        a = out.input_pos("src")
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(a))
        QTest.mouseMove(v.viewport(), v.mapFromScene(a + QPointF(-30, 200)))
        self.assertIsNotNone(v.rubber)
        self.assertTrue(v.claims(Qt.Key_Escape, Qt.NoModifier))             # (the window's Esc is not taken for it)
        QTest.keyClick(v, Qt.Key_Escape)
        self.assertIsNone(v.rubber)
        self.assertTrue(all(l.isVisible() for l in placed))                  # (the picked up link is back)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(a + QPointF(-30, 200)))
        self.assertEqual(got, [])
        self.assertFalse(v.cancelled)
        ed.select("output")
        self.assertTrue(v.items_by_id["output"].isSelected())
        QTest.keyClick(v, Qt.Key_Escape)                                      # (nothing to cancel: the selection goes)
        self.assertFalse(v.items_by_id["output"].isSelected())

    def test_moving_a_node_asks_for_the_move(self):
        ed = self.make()
        got = []
        ed.moveRequested.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["input"]
        v = ed.view
        start = v.mapFromScene(it.mapToScene(40, 12))
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(v.viewport(), start + QPoint(30, 40))
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, start + QPoint(30, 40))
        self.assertEqual(len(got), 1)
        self.assertEqual(list(got[0][1]), ["input"])

    def _mouse(self, v, kind, pos, button, buttons):
        from PySide6.QtGui import QMouseEvent
        vp = v.viewport()
        glob = QPointF(vp.mapToGlobal(pos.toPoint())) + (QPointF(pos) - QPointF(pos.toPoint()))      # (a fraction of a pixel in both)
        APP.sendEvent(vp, QMouseEvent(kind, QPointF(pos), glob, button, buttons, Qt.NoModifier))
        APP.processEvents()

    def test_the_node_views_move_with_the_middle_button_themselves_not_as_a_scroll_area(self):
        from kiasecut.ui import middledrag
        ed = self.make()
        self.assertIsNone(middledrag._area_at(ed.view.viewport()))          # (middledrag.py would scroll it, and the wheel meanwhile would scroll too)

    def test_a_node_dragged_while_the_view_is_panned_stays_where_it_is(self):
        from PySide6.QtCore import QEvent
        ed = self.make()
        v = ed.view
        it = v.items_by_id["input"]
        L, Mi, N = Qt.LeftButton, Qt.MiddleButton, Qt.NoButton
        P, M, R = QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease
        start = QPointF(v.mapFromScene(it.mapToScene(40, 12)))
        self._mouse(v, P, start, L, L)
        p = start + QPointF(30, 20)
        self._mouse(v, M, p, N, L)
        at = QPointF(it.pos())
        self._mouse(v, P, p, Mi, L | Mi)
        for k in range(1, 4):                                 # (the middle button moves the view meanwhile: the node does not slide with it)
            self._mouse(v, M, p + QPointF(30 * k, 17 * k), N, L | Mi)
            self.assertEqual(it.pos(), at)
        self.assertNotEqual(v.horizontalScrollBar().value(), 0)
        self._mouse(v, R, p + QPointF(90, 51), Mi, L)
        self._mouse(v, R, p + QPointF(90, 51), L, N)

    def test_panning_by_fractions_of_a_pixel_does_not_lose_them(self):
        from PySide6.QtCore import QEvent
        ed = self.make()
        v = ed.view
        h0 = v.horizontalScrollBar().value()
        at = QPointF(200.0, 200.0)
        self._mouse(v, QEvent.MouseButtonPress, at, Qt.MiddleButton, Qt.MiddleButton)
        for k in range(1, 51):                                # (50 moves of 0.4 px: 20 px in all, not 0 as each one rounds to)
            self._mouse(v, QEvent.MouseMove, at + QPointF(0.4 * k, 0), Qt.NoButton, Qt.MiddleButton)
        self.assertAlmostEqual(h0 - v.horizontalScrollBar().value(), 20, delta=1)          # (before the release: the glide goes on after it)
        self._mouse(v, QEvent.MouseButtonRelease, at + QPointF(20, 0), Qt.MiddleButton, Qt.NoButton)

    def test_the_wheel_zooms_while_something_is_dragged_whatever_it_does_otherwise(self):
        import time
        from PySide6.QtGui import QWheelEvent
        from kiasecut import mousemap
        self.addCleanup(mousemap.state.set, mousemap.BUILTIN, mousemap.default())
        mousemap.state.set("user:x", [b for b in mousemap.default() if b.area != "node"] + list(mousemap.NODE_SCROLL["node"]))
        ed = self.make()
        v = ed.view
        at = QPointF(300, 200)

        def wheel(buttons):
            APP.sendEvent(v.viewport(), QWheelEvent(at, QPointF(v.viewport().mapToGlobal(at.toPoint())), QPoint(), QPoint(0, 120),
                                                    buttons, Qt.NoModifier, Qt.NoScrollPhase, False))
            end = time.monotonic() + 0.5
            while time.monotonic() < end:
                APP.processEvents()
                time.sleep(0.01)
        z, y = v.transform().m11(), v.verticalScrollBar().value()
        wheel(Qt.NoButton)                                     # (the wheel scrolls in this setting)
        self.assertEqual(v.transform().m11(), z)
        self.assertNotEqual(v.verticalScrollBar().value(), y)
        wheel(Qt.LeftButton)                                   # (but while the left button holds something it zooms)
        self.assertGreater(v.transform().m11(), z)
        z, y = v.transform().m11(), v.verticalScrollBar().value()
        wheel(Qt.MiddleButton)                                 # (and while the view is moved with the middle button)
        self.assertGreater(v.transform().m11(), z)
        self.assertEqual(v.verticalScrollBar().value(), y)

    def test_the_node_list_is_left_of_the_graph_and_the_param_panel_right_of_it(self):
        ed = self.make()
        order = [ed.split.widget(i) for i in range(ed.split.count())]
        self.assertEqual(order, [ed.picker, ed.view, ed.panel])

    def test_dragged_nodes_snap_to_the_grid(self):
        from kiasecut.ui import node_editor
        ed = self.make()
        got = []
        ed.moveRequested.connect(lambda *a: got.append(a))
        v = ed.view
        it = v.items_by_id["input"]
        start = v.mapFromScene(it.mapToScene(40, 12))
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(v.viewport(), start + QPoint(33, 47))
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, start + QPoint(33, 47))
        x, y = got[-1][1]["input"]
        self.assertEqual((x % node_editor.GRID, y % node_editor.GRID), (0, 0))
        v.snap = False
        start = v.mapFromScene(it.mapToScene(40, 12))
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(v.viewport(), start + QPoint(7, 3))
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, start + QPoint(7, 3))
        self.assertNotEqual(got[-1][1]["input"][0] % node_editor.GRID, 0)

    def test_a_selection_dragged_together_snaps_once_and_its_links_follow(self):
        from kiasecut.ui import node_editor, node_items
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 7, 153)
        ed = self.make(build)
        v = ed.view
        for it in v.items_by_id.values():
            it.setSelected(True)
        grab = v.items_by_id["input"]
        apart = {nid: it.pos() - grab.pos() for nid, it in v.items_by_id.items()}
        moved = []
        real = v.moves_done

        def counted():
            moved.append(set(v.moved_ids or ()))
            real()
        v.moves_done = counted
        start = v.mapFromScene(grab.mapToScene(40, 12))
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        steps = []
        real_snap = v._snap_grabbed

        def snap(ctrl):                                            # (the grid was taken as the nodes moved: nothing is left to put right)
            at = {nid: it.pos() for nid, it in v.items_by_id.items()}
            real_snap(ctrl)
            steps.append(at == {nid: it.pos() for nid, it in v.items_by_id.items()})
        v._snap_grabbed = snap
        QTest.mouseMove(v.viewport(), start + QPoint(33, 47))
        QTest.mouseMove(v.viewport(), start + QPoint(71, 58))
        self.assertIsNone(node_items.MOVE_SHIFT)
        self.assertEqual(((grab.pos().x() % node_editor.GRID), grab.pos().y() % node_editor.GRID), (0, 0))
        for nid, it in v.items_by_id.items():                     # (the others keep where they were from it)
            self.assertEqual(it.pos() - grab.pos(), apart[nid], nid)
        self.assertTrue(steps and all(steps))
        self.assertTrue(moved and all(moved))
        for ln, a, b, sock, out in v.link_items:                  # (every link drawn to where its sockets are now)
            self.assertEqual(ln.ends, (v.items_by_id[a].output_pos(out), v.items_by_id[b].input_pos(sock)))
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, start + QPoint(71, 58))

    def test_delete_and_mute_keys(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
        ed = self.make(build)
        removed, muted, picked = [], [], []
        ed.removeRequested.connect(lambda *a: removed.append(a))
        ed.muteRequested.connect(lambda *a: muted.append(a))
        ed.nodeSelected.connect(lambda *a: picked.append(a))
        ed.select("math1")
        self.assertEqual(picked[-1], ("e1", "math1"))
        QTest.keyClick(ed.view, Qt.Key_M)
        QTest.keyClick(ed.view, Qt.Key_X)
        self.assertEqual(muted, [("e1", ["math1"], True)])
        self.assertEqual(removed, [("e1", ["math1"])])
        ed.select("output")
        QTest.keyClick(ed.view, Qt.Key_X)
        self.assertEqual(len(removed), 1)                       # (the output stays)

    def row_pos(self, ed, nid, name):
        """Scene point of the middle of the field of parameter name of node nid."""
        it = ed.view.items_by_id[nid]
        r = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == name)
        return it.mapToScene(it.field_rect(r).center())

    def test_number_field_scrubs_and_is_hidden_when_linked(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got, live = [], []
        ed.paramEdited.connect(lambda *a: got.append(a))
        ed.paramLive.connect(lambda *a: live.append(a))
        at = self.row_pos(ed, "math1", "value")
        self.drag(ed, at, at + QPointF(40, 0))
        self.assertTrue(live)                                           # (the preview followed the drag...)
        self.assertEqual(len(got), 1)                                   # ...and one edit came when it was let go
        self.assertEqual(got[0][2], live[-1][3])
        self.assertTrue(got)
        eid, key, value = got[-1]
        self.assertEqual((eid, key), ("e1", "math1.value"))
        self.assertGreater(value, 0.5)                                  # (dragged right: more)
        it = ed.view.items_by_id["math1"]
        row = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "value")
        self.assertTrue(it.has_field(row))
        it.linked.add("b")                                                 # (B is one socket: its number box and its picture)
        self.assertFalse(it.has_field(row))

    def test_wheel_zooms_ctrl_and_shift_scroll(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QWheelEvent
        ed = self.make()
        v = ed.view
        pos = QPointF(100, 100)

        def wheel(delta, mods):
            v.wheelEvent(QWheelEvent(pos, v.mapToGlobal(pos.toPoint()), QPoint(0, 0), QPoint(0, delta), Qt.NoButton, mods, Qt.NoScrollPhase, False))
            glide = getattr(v, "_zoom_glide", None)
            while glide is not None and glide.left:       # (the wheel's zoom glides: let it end)
                glide.last -= 1.0
                glide.step()
        k0, under = v.transform().m11(), v.mapToScene(pos.toPoint())
        wheel(120, Qt.NoModifier)
        self.assertGreater(v.transform().m11(), k0)                     # up: zoom in
        moved = v.mapToScene(pos.toPoint()) - under
        self.assertLess(abs(moved.x()) + abs(moved.y()), 2.0)           # (the point under the pointer stays)
        wheel(-120, Qt.NoModifier)
        self.assertAlmostEqual(v.transform().m11(), k0, places=3)
        h0, v0 = v.horizontalScrollBar().value(), v.verticalScrollBar().value()
        wheel(-120, Qt.ShiftModifier)
        self.assertEqual(v.verticalScrollBar().value(), v0)             # Shift: sideways, as on the timeline
        self.assertEqual(v.transform().m11(), k0)
        h1 = v.horizontalScrollBar().value()
        wheel(-120, Qt.ControlModifier)
        self.assertEqual(v.horizontalScrollBar().value(), h1)           # Ctrl: up / down, not zoom
        self.assertEqual(v.transform().m11(), k0)

    def test_enter_in_the_number_box_does_not_rebuild_the_nodes_under_its_own_key(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        seen = []
        ed.paramEdited.connect(lambda *a: (seen.append(a), ed.rebuild()))               # (what the window does with an edit)
        it = ed.view.items_by_id["math1"]
        row = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "value")
        ed.field_clicked(it, row, 0, QPointF(0, 0))
        box = ed.edit_proxy.widget()
        box.setText("0.7")
        QTest.keyClick(box, Qt.Key_Return)                                              # (it used to crash here: the box was deleted while it handled the key)
        QApplication.processEvents()
        self.assertEqual(seen[-1], ("e1", "math1.value", 0.7))

    def test_pressing_elsewhere_closes_the_number_box_keeping_the_text(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.paramEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["math1"]
        row = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "value")
        ed.field_clicked(it, row, 0, QPointF(0, 0))                     # the box opens
        self.assertIsNotNone(ed.edit_proxy)
        ed.edit_proxy.widget().setText("0.9")
        self.click(ed, QPointF(-400, -400))                             # an empty place
        self.assertIsNone(ed.edit_proxy)
        QApplication.processEvents()                                    # (the edit comes a turn after the key: the box is not rebuilt away while it handles it)
        self.assertEqual(got[-1], ("e1", "math1.value", 0.9))

    def test_the_number_box_is_for_digits_and_not_for_an_input_method(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        it = ed.view.items_by_id["math1"]
        row = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "value")
        ed.field_clicked(it, row, 0, QPointF(0, 0))
        box = ed.edit_proxy.widget()
        self.assertTrue(box.inputMethodHints() & Qt.ImhFormattedNumbersOnly)         # (a 注音 / 拼音 input method must not take the digits)
        self.assertFalse(box.testAttribute(Qt.WA_InputMethodEnabled))
        QTest.keyClicks(box, "12.5")
        self.assertEqual(box.text(), "12.5")

    def test_number_field_scrubs_up_and_down(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.paramEdited.connect(lambda *a: got.append(a))
        at = self.row_pos(ed, "math1", "value")
        self.drag(ed, at, at + QPointF(0, -20))                         # up: more, a step per 2 px
        self.assertAlmostEqual(got[-1][2], 0.5 + 10 * 1.0, 4)           # (a range of 2000: a step is 1)
        self.drag(ed, at, at + QPointF(0, 20))                          # down: less
        self.assertAlmostEqual(got[-1][2], 0.5, 4)

    def test_a_number_hops_up_as_it_grows_and_down_as_it_shrinks_inside_its_box(self):
        from kiasecut.ui import motion
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        at = self.row_pos(ed, "math1", "value")
        it = ed.view.items_by_id["math1"]
        row = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "value")
        v = ed.view
        pa = v.mapFromScene(at)
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, pa)
        QTest.mouseMove(v.viewport(), v.mapFromScene(at + QPointF(0, -20)))
        hop = it.hops[(row["y"], 0)]
        self.assertEqual(hop.off, motion.HOP_PX)                        # (up: more, the number is lifted)
        box = it.field_rect(row)
        self.assertEqual(it.hopped(box, row).top(), box.top() - motion.HOP_PX)
        QTest.mouseMove(v.viewport(), v.mapFromScene(at + QPointF(0, 20)))
        self.assertEqual(hop.off, -motion.HOP_DOWN_PX)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(at + QPointF(0, 20)))
        QTest.qWait(motion.HOP_MS + 100)
        self.assertEqual(hop.off, 0.0)
        self.assertEqual(it.hopped(box, row), box)

    def test_every_change_starts_the_hop_again_and_the_wheel_hops_too(self):
        from kiasecut.ui import motion
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        it = ed.view.items_by_id["math1"]
        row = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "value")
        hop = it.hop(row, 0)
        hop.kick(1)
        QTest.qWait(30)
        self.assertLess(hop.off, motion.HOP_PX)
        hop.kick(1)                                                         # (a change right after: back to the offset, not skipped)
        self.assertEqual(hop.off, motion.HOP_PX)
        QTest.qWait(motion.HOP_MS + 100)
        at = ed.view.mapFromScene(it.mapToScene(it.field_rect(row).center()))
        e = QWheelEvent(QPointF(at), ed.view.viewport().mapToGlobal(QPointF(at)), QPoint(), QPoint(0, -120), Qt.NoButton,
                        Qt.ControlModifier, Qt.NoScrollPhase, False)
        self.assertTrue(ed.ctrl_wheel(ed.view, e))
        self.assertEqual(ed.view.items_by_id["math1"].hops[(row["y"], 0)].off, -motion.HOP_DOWN_PX)   # (down: smaller, it hops down)

    def test_the_edit_box_is_the_field_itself(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.STRING, "value": "a\nb", "lines": 2}, 0, 150, base="s")
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 400)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        it = ed.view.items_by_id["s1"]
        r = next(r for r in it.rows if r["kind"] == "string")
        ed.field_clicked(it, r, 0, QPointF(0, 0))
        box = ed.edit_proxy.widget()
        self.assertEqual(it.typing, (r["y"], 0))                           # (the node draws the box, not the words under it)
        self.assertTrue(box.testAttribute(Qt.WA_TranslucentBackground))
        self.assertEqual(box.verticalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        self.assertEqual(box.width(), round(it.field_rect(r).width()))
        self.assertEqual(box.toPlainText(), "a\nb")
        lay = box.document().documentLayout()
        first, second = (lay.blockBoundingRect(box.document().findBlockByNumber(i)) for i in (0, 1))
        self.assertAlmostEqual(second.top() - first.top(), 22, delta=1)       # (a line every ROW, as the node draws them)
        QTest.keyClick(box, Qt.Key_Escape)
        self.assertIsNone(it.typing)
        m = ed.view.items_by_id["math1"]
        row = next(r for r in m.rows if r["kind"] == "param" and r["p"].name == "value")
        ed.field_clicked(m, row, 0, QPointF(0, 0))
        le = ed.edit_proxy.widget()
        self.assertEqual((m.typing, le.hasFrame(), le.alignment() & Qt.AlignHCenter), ((row["y"], 0), False, Qt.AlignHCenter))
        QTest.keyClick(le, Qt.Key_Escape)
        ed.edit_finish(False)
        self.assertIsNone(m.typing)

    def test_number_scrub_is_endless_and_gives_the_pointer_back(self):
        from kiasecut.ui import wrapdrag
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        at = self.row_pos(ed, "math1", "value")
        it = ed.view.items_by_id["math1"]
        v = ed.view
        pa, pb = v.mapFromScene(at), v.mapFromScene(at + QPointF(0, -20))
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, pa)
        self.assertIsNotNone(it.drag["wrap"])                           # (the drag goes by wrapdrag.py: no edge stops it)
        QTest.mouseMove(v.viewport(), pb)
        self.assertTrue(it.drag["wrap"].on)
        self.assertTrue(wrapdrag.hider().hidden)                        # (the pointer hidden while the number moves)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, pb)
        self.assertFalse(wrapdrag.hider().hidden)

    def test_a_link_dragged_out_of_an_input_and_let_go_in_the_empty_asks_for_a_node(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        asked = []
        ed.add_menu = lambda pos, gpos, link=None, feed=None: asked.append(feed)
        it = ed.view.items_by_id["math1"]
        a = it.input_pos("b")
        self.assertEqual(ed.view.socket_at(a), ("in", "math1", "b"))
        self.drag(ed, a, a + QPointF(-250, 120))                          # (the empty)
        self.assertEqual(asked, [("math1", "b")])

    def test_a_finger_takes_the_nearest_socket_not_the_row_above(self):
        from kiasecut.ui import touch
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        v = self.make(build).view
        self.addCleanup(setattr, touch, "_finger", False)
        touch._finger = True                                                # (its reach is wider than the rows are apart)
        it = v.items_by_id["math1"]
        spots = [(("in", "math1", s), at) for s, at in it.sockets()] + [(("out", "math1", s), at) for s, at in it.outputs()]
        self.assertGreater(len(spots), 2)
        for want, at in spots:
            self.assertEqual(v.socket_at(at), want)
        a = it.input_pos("b")
        self.assertIsNone(v.socket_at(a - QPointF(40, 0)))
        v.scale(0.5 / v.transform().m11(), 0.5 / v.transform().m11())       # (seen small: beside the node it reaches as far on the screen)
        self.assertEqual(v.socket_at(a - QPointF(40, 0)), ("in", "math1", "b"))
        touch._finger = False
        self.assertIsNone(v.socket_at(a - QPointF(40, 0)))

    def test_ctrl_wheel_over_a_field_changes_its_value(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QWheelEvent

        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.paramEdited.connect(lambda *a: (got.append(a), ed.params.__setitem__(a[1], a[2])))     # (the main window keeps the value: here the test)
        it = ed.view.items_by_id["math1"]
        v = ed.view

        def wheel(row, delta, mods=Qt.ControlModifier):
            at = QPointF(v.mapFromScene(it.mapToScene(it.field_rect(row).center())))
            v.wheelEvent(QWheelEvent(at, v.mapToGlobal(at.toPoint()), QPoint(0, 0), QPoint(0, delta), Qt.NoButton, mods, Qt.NoScrollPhase, False))
        tick = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "clamp_on")
        wheel(tick, 120)
        self.assertEqual(got[-1], ("e1", "math1.clamp_on", True))              # up: on
        before = len(got)
        wheel(tick, 120)
        self.assertEqual(len(got), before)                                      # (already on: nothing)
        wheel(tick, -120)
        self.assertEqual(got[-1], ("e1", "math1.clamp_on", False))              # down: off
        num = next(r for r in it.rows if r["kind"] == "param" and r["p"].type == "float")
        was = ed.field_number("math1", num, 0)
        wheel(num, 120)
        self.assertAlmostEqual(got[-1][2], was + 0.01, places=4)                # a notch: 0.01
        wheel(num, -240)
        self.assertAlmostEqual(got[-1][2], was - 0.01, places=4)
        menu = next(r for r in it.rows if r["kind"] == "param" and r["p"].type == "menu")
        now = fx_menu_index(menu["p"], ed.node_values("math1").get(menu["p"].name))
        wheel(menu, -120)                                                       # down: the next choice
        self.assertEqual(got[-1][2], menu["p"].items[now + 1])
        n = len(got)
        wheel(num, 120, Qt.NoModifier)                                          # (without Ctrl: the view zooms, nothing is edited)
        self.assertEqual(len(got), n)

    def test_tick_flips_and_menu_choices_are_asked_for(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.paramEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["math1"]
        r = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == "clamp_on")
        ed.field_clicked(it, r, 0, QPointF(0, 0))
        self.assertEqual(got, [("e1", "math1.clamp_on", True)])
        self.assertEqual(ed.field_number("math1", r, 0), None)

    def test_typed_number_and_clamp(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:bulge"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.paramEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["builtin_bulge1"]
        r = next(r for r in it.rows if r["kind"] == "param" and r["p"].type == "float")
        ed.set_number("builtin_bulge1", r, 0, 1e9)
        self.assertEqual(got[-1][2], 1e6)                                  # (typing has no range, only a sane end)
        ed.set_number("builtin_bulge1", r, 0, 1e9, final=False)             # dragging: the field's own range
        self.assertEqual(ed._scrub[3], r["p"].hi)

    def test_values_follow_the_effect_without_redrawing(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        item = ed.view.items_by_id["math1"]
        c = clip_with(build)
        c["effects"][0]["params"]["math1.value"] = 0.9
        c["effects"][0]["graph"] = ed.graph
        ed.show_clip(c)
        self.assertIs(ed.view.items_by_id["math1"], item)
        self.assertEqual(ed.node_values("math1").get("value"), 0.9)

    def test_nothing_new_is_not_drawn_again(self):
        """The clip is shown again with every step of a drag of its place: the nodes are drawn only when what they show changed."""
        ed = self.with_math()
        ed.resize(900, 500)
        ed.show()
        self.addCleanup(ed.hide)
        painted = []
        real = node_view.Keeper.begin                         # (each paintEvent of a view begins with it; this one's only: the editors of the tests before are still shown,
        p = mock.patch.object(node_view.Keeper, "begin",      #  and one of them has a number that goes on hopping for half a second)
                              lambda keeper: (painted.append(1) if keeper is ed.view.keeper else None, real(keeper)))
        p.start()
        self.addCleanup(p.stop)

        def shown(c, t=0):
            APP.processEvents()
            del painted[:]
            ed.show_clip(c, t=t)
            APP.processEvents()
            return bool(painted)
        clip = copy.deepcopy(ed.clip)
        shown(clip)
        ed.view.viewport().update()
        APP.processEvents()
        self.assertTrue(painted)                              # (it can be seen)
        for x in (0.1, 0.2):
            clip = copy.deepcopy(clip)
            clip["transform"] = dict(clip.get("transform") or {}, x=x)
            self.assertFalse(shown(clip))
        params = clip["effects"][0]["params"]
        params["math1.value"] = 0.9
        self.assertTrue(shown(clip))
        params["math1.value"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [1_000_000, 1.0, 0, 0, 0, 0]]}
        self.assertTrue(shown(clip))
        params["math1.value"]["keys"][0][1] = 0.5             # (written into, as an edit does)
        self.assertTrue(shown(clip))
        self.assertTrue(shown(clip, t=500_000))
        self.assertFalse(shown(clip, t=500_000))
        c = copy.deepcopy(clip)                               # a number dragged in its node and given up, or refused: the clip as it was
        row = next(r for r in ed.view.items_by_id["math1"].rows if r["kind"] == "param" and r["p"].name == "value")
        shown(c, t=500_000)
        for final in (False, True):
            ed.set_number("math1", row, 0, 0.7, final=final)
            ed._scrub = None
            APP.processEvents()
            self.assertTrue(shown(c, t=500_000), f"final {final}")
        ed.vfx_users = {"v": 2}                               # (how many use a VFX Node: written on its group node)
        self.assertTrue(shown(c, t=500_000))
        self.assertFalse(shown(c, t=500_000))
        ed.view.set_backdrop_visible(True)                    # (the clip's own handles are over the picture)
        self.assertTrue(shown(clip, t=500_000))

    def click(self, ed, scene_pos):
        v = ed.view
        pt = v.mapFromScene(scene_pos)
        QTest.mouseClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, pt)

    def with_math(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        return self.make(build)

    def test_a_real_click_on_a_tick_menu_and_number(self):
        ed = self.with_math()
        got = []
        ed.paramEdited.connect(lambda *a: got.append(a))
        it = ed.view.items_by_id["math1"]

        def field(name):
            r = next(r for r in it.rows if r["kind"] == "param" and r["p"].name == name)
            return it.mapToScene(it.field_rect(r).center())
        self.click(ed, field("clamp_on"))
        self.assertEqual(got[-1], ("e1", "math1.clamp_on", True))
        shown = []
        ed.popup = lambda menu, pos: shown.append([x.text() for x in menu.actions()])
        self.click(ed, field("op"))
        self.assertEqual(shown, [])                                     # (the long menus open their choices in groups side by side, not as a plain menu)
        menu = ed.group_menu
        self.assertEqual([lst.item(0).text() for lst in menu.lists][:2], ["相加", "最小"])
        lst = menu.lists[0]
        lst.clicked.emit(lst.model().index(2, 0))
        self.assertEqual(got[-1], ("e1", "math1.op", "相乘"))
        self.click(ed, field("value"))                                  # (a click: a box to type in)
        self.assertIsNotNone(ed.edit_proxy)
        ed.edit_proxy.widget().setText("2.5")
        ed.edit_proxy.widget().returnPressed.emit()
        QApplication.processEvents()
        self.assertEqual(got[-1], ("e1", "math1.value", 2.5))

    def test_ghost_socket_drag_makes_a_parameter(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 150)
            ng.add_node(e["graph"], {"type": ng.PARAMS}, -300, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got = []
        ed.exposeRequested.connect(lambda *a: got.append(a))
        ghost = next(at for out, at in ed.view.items_by_id["params1"].outputs() if out == "\0ghost")
        self.drag(ed, ghost, ed.view.items_by_id["math1"].input_pos("param:value"))
        self.assertEqual(got, [("e1", "params1", "math1", "param:value")])

    def test_input_node_has_an_empty_socket_that_makes_a_parameter(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got, links = [], []
        ed.exposeRequested.connect(lambda *a: got.append(a))
        ed.connectRequested.connect(lambda *a: links.append(a))
        inp = ed.view.items_by_id["input"]
        self.assertEqual([o for o, _ in inp.outputs()], ["", "\0ghost"])             # the picture, then the empty one
        ghost = next(at for out, at in inp.outputs() if out == "\0ghost")
        self.drag(ed, ghost, ed.view.items_by_id["math1"].input_pos("param:value"))
        self.assertEqual(got, [("e1", "input", "math1", "param:value")])
        self.drag(ed, inp.output_pos(""), ed.view.items_by_id["math1"].input_pos("src"))       # (the picture still links)
        self.assertEqual(links, [("e1", "input", "math1", "src", "")])

    def test_menu_switch_empty_socket_makes_an_option_and_the_menu_edits_them(self):
        from kiasecut.ui import node_editor
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/menu_switch"}, 300, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        v = ed.view
        got = []
        ed.itemRequested.connect(lambda *a: got.append(a))
        it = v.items_by_id["menu_switch1"]
        self.assertEqual([r["label"] for r in it.rows if r["kind"] == "image"],
                         ["選項 1", "選項 2", "選項 3", "（拉一條線進來新增選項）"])
        self.drag(ed, v.items_by_id["input"].output_pos(""), it.input_pos(node_editor.GHOST_ITEM))
        self.assertEqual(got, [("e1", "menu_switch1", "add", "", "", "input", "")])
        self.assertEqual(v.option_at(it.mapToScene(30, next(r["y"] for r in it.rows if r["socket"] == "i2") + 5)),
                         ("menu_switch1", "i2"))
        self.assertIsNone(v.option_at(it.mapToScene(30, next(r["y"] for r in it.rows if r["socket"] == node_editor.GHOST_ITEM) + 5)))
        ed.popup = lambda menu, pos: popped.append([a.text() for a in menu.actions() if a.text()])
        popped = []
        ed.option_menu("menu_switch1", "i2", QPoint(0, 0))
        self.assertEqual(popped, [["重新命名選項…", "往上移", "往下移", "刪除選項"]])
        ed.graph["nodes"]["menu_switch1"]["ref"] = "builtin:nodes/index_switch"            # (an Index Switch's are only numbered)
        popped.clear()
        ed.option_menu("menu_switch1", "i2", QPoint(0, 0))
        self.assertEqual(popped, [["往上移", "往下移", "刪除選項"]])

    def test_vector_node_takes_outlines_in_the_empty_socket(self):
        from kiasecut.ui import node_editor
        def build(e):
            ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": "vector", "op": "boolean"}, 300, 150, base="vec")
            ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": "shape", "asset": {"key": "shape.rect", "family": "rect"}}, -300, 150, base="rect")
            e["params"].update(ng.default_params(e["graph"]))
            e.setdefault("sources", {})["vec1"] = {"kind": "vector", "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}
        ed = self.make(build)
        v = ed.view
        got = []
        ed.itemRequested.connect(lambda *a: got.append(a))
        it = v.items_by_id["vec1"]
        self.assertEqual([r["label"] for r in it.rows if r["kind"] == "image"], ["矢量 1", "矢量 2", "（拉一條線進來新增輸入）"])
        self.assertEqual(it.out_colour(), node_editor.SOCKET_COLORS["outline"])
        self.assertEqual(it.in_colour("v1"), node_editor.SOCKET_COLORS["outline"])
        self.assertEqual(v.items_by_id["rect1"].out_colour(), node_editor.SOCKET_COLORS["outline"])
        self.drag(ed, v.items_by_id["rect1"].output_pos(""), it.input_pos(node_editor.GHOST_ITEM))
        self.assertEqual(got, [("e1", "vec1", "add", "", "", "rect1", "")])
        ed.popup = lambda menu, pos: popped.append([a.text() for a in menu.actions() if a.text()])
        popped = []
        ed.option_menu("vec1", "v2", QPoint(0, 0))
        self.assertEqual(popped, [["往上移", "往下移", "刪除選項"]])                      # (the inputs are only numbered)
        self.assertTrue(any(r["kind"] == "param" and r["label"] == "運算" for r in it.rows))

    def test_free_input_dragged_to_an_output_links_and_makes_a_parameter(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 150)
            ng.add_node(e["graph"], {"type": ng.PARAMS}, -300, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        got, made = [], []
        ed.connectRequested.connect(lambda *a: got.append(a))
        ed.exposeRequested.connect(lambda *a: made.append(a))
        math = ed.view.items_by_id["math1"]
        self.drag(ed, math.input_pos("src"), ed.view.items_by_id["input"].output_pos(""))        # input -> output
        self.assertEqual(got, [("e1", "input", "math1", "src", "")])
        ghost = next(at for out, at in ed.view.items_by_id["params1"].outputs() if out == "\0ghost")
        self.drag(ed, math.input_pos("param:value"), ghost)                                     # input -> the ghost: a new parameter
        self.assertEqual(made, [("e1", "params1", "math1", "param:value")])

    def test_a_parameter_can_be_dropped_on_a_reroute(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.PARAMS}, -300, 150)
            ng.add_node(e["graph"], {"type": ng.REROUTE}, 0, 150)
            e["graph"]["exposed"] = [{"name": "k", "label": "強度", "type": "float", "default": 0.5, "lo": 0, "hi": 1, "items": []}]
            e["params"]["expose.k"] = 0.5
        ed = self.make(build)
        got, made = [], []
        ed.connectRequested.connect(lambda *a: got.append(a))
        ed.exposeRequested.connect(lambda *a: made.append(a))
        rr = ed.view.items_by_id["reroute1"]
        outs = dict(ed.view.items_by_id["params1"].outputs())
        self.drag(ed, outs["k"], rr.input_pos("src"))
        self.assertEqual(got, [("e1", "params1", "reroute1", "src", "k")])
        self.drag(ed, outs["\0ghost"], rr.input_pos("src"))
        self.assertEqual(made, [("e1", "params1", "reroute1", "src")])

    def test_existing_parameter_output_links_with_its_name(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 150)
            n = ng.add_node(e["graph"], {"type": ng.PARAMS}, -300, 150)
            e["graph"]["exposed"] = [{"name": "k", "label": "強度", "type": "float", "default": 0.5, "lo": 0, "hi": 1, "items": []}]
            e["params"]["expose.k"] = 0.5
        ed = self.make(build)
        got = []
        ed.connectRequested.connect(lambda *a: got.append(a))
        at = next(at for out, at in ed.view.items_by_id["params1"].outputs() if out == "k")
        self.drag(ed, at, ed.view.items_by_id["math1"].input_pos("param:value"))
        self.assertEqual(got, [("e1", "params1", "math1", "param:value", "k")])

    def test_ctrl_right_drag_cuts_links(self):
        ed = self.make()
        got = []
        ed.disconnectManyRequested.connect(lambda *a: got.append(a))
        a = ed.view.items_by_id["input"].output_pos()
        b = ed.view.items_by_id["output"].input_pos("src")
        mid = (a + b) / 2
        v = ed.view
        p0, p1 = v.mapFromScene(mid + QPointF(0, -40)), v.mapFromScene(mid + QPointF(0, 40))
        QTest.mousePress(v.viewport(), Qt.RightButton, Qt.ControlModifier, p0)
        QTest.mouseMove(v.viewport(), v.mapFromScene(mid))
        QTest.mouseMove(v.viewport(), p1)
        QTest.mouseRelease(v.viewport(), Qt.RightButton, Qt.ControlModifier, p1)
        self.assertEqual(got, [("e1", [("output", "src")])])

    def test_media_dragged_in_is_requested_as_source_nodes(self):
        from kiasecut.ui.timeline import MEDIA_MIME
        ed = self.make()
        got = []
        ed.mediaDropped.connect(lambda *a: got.append(a))
        v = ed.view
        md = QMimeData()
        md.setData(MEDIA_MIME, b"m1,cmp:k1")
        at = QPointF(v.mapFromScene(QPointF(50, 60)))
        v.dropEvent(QDropEvent(at, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(len(got), 1)
        eid, ids, paths, x, y = got[0]
        self.assertEqual((eid, ids, paths), ("e1", ["m1", "cmp:k1"], []))
        self.assertAlmostEqual(x, 50, delta=2)
        self.assertAlmostEqual(y, 60, delta=2)

    def test_an_effect_of_the_vfx_tab_dragged_in_is_requested_as_a_filter_node(self):
        import json
        from kiasecut.ui.vfx_panel import FX_MIME
        ed = self.make()
        got = []
        ed.addRequested.connect(lambda *a: got.append(a))
        v = ed.view
        at = QPointF(v.mapFromScene(QPointF(50, 60)))
        for payload in (b"builtin:emboss", json.dumps({"effect": {"filter": "builtin:emboss", "params": {"strength": 2.0}}, "clip": "c1"}).encode()):
            md = QMimeData()
            md.setData(FX_MIME, payload)
            v.dropEvent(QDropEvent(at, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual([(a[0], a[1]["type"], a[1]["ref"]) for a in got], [("e1", ng.FILTER, "builtin:emboss")] * 2)
        self.assertEqual(got[1][1]["set"], {"strength": 2.0})                     # (an effect off a clip: its settings come along)
        for payload in (fx.GRAPH.encode(), b"builtin:no_such_thing", b'{"vfx": "nope"}'):
            md = QMimeData()
            md.setData(FX_MIME, payload)
            self.assertFalse(v._takes(md), payload)

    def test_a_particle_setting_dragged_in_is_requested_as_a_particle_system_node(self):
        from kiasecut.ui.timeline import MEDIA_MIME
        ed = self.make()
        got, media = [], []
        ed.addRequested.connect(lambda *a: got.append(a))
        ed.mediaDropped.connect(lambda *a: media.append(a))
        a = next(a for a in assets.ASSETS if a.cat == "particle")
        md = QMimeData()
        md.setData(MEDIA_MIME, assets.ident(a.key, "#ffffff", "#000000").encode())
        v = ed.view
        v.dropEvent(QDropEvent(QPointF(v.mapFromScene(QPointF(50, 60))), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(media, [])
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0][1]["type"], got[0][1]["ref"]), (ng.FILTER, "builtin:particle_system"))
        self.assertEqual(got[0][1]["set"], assets.particle_values(a.key.split(".", 1)[1]))

    def test_the_node_picker_is_off_to_begin_with_and_lists_the_add_menus_nodes(self):
        ed = self.make()
        self.assertFalse(ed.picker.isVisible())
        self.assertFalse(ed.picker_btn.isChecked())
        ed.picker_btn.setChecked(True)
        self.assertTrue(ed.picker.isVisible())
        tree = ed.picker.tree

        def leaves(item=None):
            kids = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())] if item is None else [item.child(i) for i in range(item.childCount())]
            return [x for k in kids for x in ([k] if k.data(0, Qt.UserRole) else leaves(k))]
        found = [json.loads(x.data(0, Qt.UserRole)) for x in leaves()]
        self.assertIn({"type": ng.FILTER, "ref": "builtin:nodes/mix"}, found)
        self.assertGreater(len(found), 100)
        ed.picker.search.setText("mix")                              # (typed: the matches in a list, as the menu's search)
        first = json.loads(tree.topLevelItem(0).data(0, Qt.UserRole))
        self.assertEqual(first["ref"], "builtin:nodes/mix")
        ed.picker_btn.setChecked(False)
        self.assertFalse(ed.picker.isVisible())

    def test_a_node_dragged_from_the_picker_is_added_where_it_is_let_go(self):
        from kiasecut.ui.node_picker import NODE_MIME
        ed = self.make()
        got = []
        ed.addRequested.connect(lambda *a: got.append(a))
        md = QMimeData()
        md.setData(NODE_MIME, json.dumps({"type": ng.FILTER, "ref": "builtin:nodes/mix"}).encode())
        v = ed.view
        v.dropEvent(QDropEvent(QPointF(v.mapFromScene(QPointF(300, 200))), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(len(got), 1)
        eid, node, x, y = got[0]
        self.assertEqual((eid, node["ref"], node["drop"]), ("e1", "builtin:nodes/mix", True))
        self.assertAlmostEqual(x + 105, 300, delta=22)               # (its middle is at the pointer, on the grid)
        self.assertAlmostEqual(y + 12, 200, delta=22)

    def picker_drag(self, ed):
        """What the main window does with addRequested (on_node_add): make the node, then carry it unless it was dropped."""
        def add(eid, node, x, y):
            node = dict(node)
            dropped = node.pop("drop", False)
            nid = ng.add_node(ed.graph, node, x, y)
            ed.rebuild()
            if not dropped:
                ed.carry([nid])
        ed.addRequested.connect(add)

    def test_a_node_dragged_from_the_picker_is_there_while_it_is_dragged_and_lights_the_link_it_is_over(self):
        from kiasecut.ui.node_picker import NODE_MIME
        ed = self.make()
        self.picker_drag(ed)
        md = QMimeData()
        md.setData(NODE_MIME, json.dumps({"type": ng.FILTER, "ref": "builtin:nodes/exposure"}).encode())
        v = ed.view
        a, b = v.items_by_id["input"].output_pos(), v.items_by_id["output"].input_pos("src")
        before = set(v.items_by_id)
        far, mid = QPointF(300, -300), (a + b) / 2
        v.dragEnterEvent(QDragEnterEvent(QPoint(v.mapFromScene(far)), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        new = set(v.items_by_id) - before
        self.assertEqual(len(new), 1)                                  # (the node itself, panel and sockets, is in the graph)
        self.assertIsNotNone(v.carrying)
        self.assertIsNone(v.over)
        v.dragMoveEvent(QDragMoveEvent(QPoint(v.mapFromScene(mid)), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertIsNotNone(v.over)                                   # (the link under it is lit)
        got = []
        ed.insertRequested.connect(lambda *x: got.append(x))
        v.dropEvent(QDropEvent(QPointF(v.mapFromScene(mid)), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        self.assertIsNone(v.carrying)
        self.assertEqual(len(got), 1)                                  # (let go on the link: it goes into it)
        self.assertEqual(got[0][1], next(iter(new)))

    def test_a_node_dragged_out_of_the_graph_again_is_taken_back(self):
        from kiasecut.ui.node_picker import NODE_MIME
        ed = self.make()
        self.picker_drag(ed)
        removed = []
        ed.removeRequested.connect(lambda eid, ids: removed.append(ids))
        md = QMimeData()
        md.setData(NODE_MIME, json.dumps({"type": ng.FILTER, "ref": "builtin:nodes/exposure"}).encode())
        v = ed.view
        v.dragEnterEvent(QDragEnterEvent(QPoint(v.mapFromScene(QPointF(300, -300))), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        nid = v.carrying["ids"][0]
        v.dragLeaveEvent(QDragLeaveEvent())
        self.assertIsNone(v.carrying)
        self.assertEqual(removed, [[nid]])

    def test_blender_mark_is_not_shown_in_the_node_editor(self):
        self.assertEqual(ng.short_name("[Blender] Color Ramp"), "Color Ramp")
        self.assertEqual(ng.short_name("模糊"), "模糊")
        self.assertEqual(ng.title({"type": ng.FILTER, "ref": "builtin:blender_color_ramp"}), "Color Ramp")
        ed = self.make()
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(0, 0), QPoint(0, 0))

        def names(menu):
            for a in menu.actions():
                yield a.text()
                if a.menu():
                    yield from names(a.menu())
        self.assertFalse([n for n in names(menus[0]) if "[Blender]" in n])

    def test_add_menu_follows_blenders_order(self):
        ed = self.make()
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(0, 0), QPoint(0, 0))

        def tree(menu):
            return {a.text(): (tree(a.menu()) if a.menu() else None) for a in menu.actions() if a.text()}
        top = tree(menus[0])
        self.assertEqual([k for k in top if k != "搜尋節點…"],
                         ["輸入", "輸出", "路徑", "色彩", "創意", "效果", "去背", "遮罩", "紋理", "變換", "工具", "KiaseCut 效果", "字串", "時間", "列表", "聲音", "佈局"])   # (路徑, 字串, 列表, 聲音: KiaseCut's own)
        self.assertEqual(list(top["路徑"]), ["形狀", "文字", "SVG 圖片", "路徑（用鋼筆、鉛筆畫）", "線", "螺旋線", "組合", "變換", "取點與量測", "外觀與輪廓", "變形", "逐項（文字、多個形狀）", "重複"])
        self.assertEqual(list(top["輸入"])[:2], ["常數", "輸入（片段的畫面）"])
        self.assertEqual(list(top["輸入"]["常數"]), ["布林", "顏色", "字體", "整數", "整數向量", "選單", "字串", "數值", "向量", "曲線"])   # (Blender's, then KiaseCut's own)
        self.assertEqual(list(top["色彩"])[0], "調整")
        self.assertEqual(list(top["效果"])[:3], ["模糊", "擴張／侵蝕", "濾波"])
        self.assertEqual(list(top["工具"])[:3], ["數學", "向量", "正規化"])
        self.assertEqual(list(top["工具"]["向量"]), ["合併 XYZ", "映射範圍", "混合", "分離 XYZ", "向量曲線", "向量數學", "向量旋轉"])
        self.assertIn("場景", top["輸入"])
        self.assertIn("混合", top["色彩"])
        self.assertNotIn("混合", top["KiaseCut 效果"])
        self.assertTrue(any("模糊" in k for sub in top["KiaseCut 效果"].values() for k in sub))
        self.assertNotIn("圖片來源", {k for sub in top.values() if sub for k in sub})
        menus[0].search.setText("向量數學")
        res = menus[0].results
        self.assertTrue(any("向量" in res.item(i).text() for i in range(res.count())))

    def test_every_tool_node_has_a_place_in_the_menu(self):
        from kiasecut import nodemenu
        from kiasecut.ui.node_editor import node_refs
        for ref in node_refs():
            self.assertIn(ref, nodemenu.placed(), ref)
        for ref in nodemenu.placed():
            self.assertIn(ref, set(fx.builtin_refs(nodes=True)) | set(node_refs()), ref)

    def test_add_menu_searches(self):
        ed = self.make()
        asked = []
        ed.addRequested.connect(lambda *a: asked.append(a[1]))
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(5, 6), QPoint(0, 0))
        menu = menus[0]
        menu.search.setText("blur")
        self.assertTrue(menu.results.count() and all(menu.results.item(i).flags() & Qt.ItemIsEnabled for i in range(menu.results.count())))
        menu.search.setText("zzzzqq")
        self.assertFalse(menu.results.item(0).flags() & Qt.ItemIsEnabled)
        menu.search.setText("圓")
        menu.search.returnPressed.emit()
        self.assertEqual(asked[-1]["kind"], "shape")

    def test_add_menu_search_knows_other_names(self):
        ed = self.make()
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(5, 6), QPoint(0, 0))
        menu = menus[0]

        def found(text):
            menu.search.setText(text)
            return " ".join(menu.results.item(i).text() for i in range(menu.results.count()))
        add = found("add")
        self.assertIn("混合", add)
        self.assertIn("數學", add)
        self.assertIn("Glare", found("bloom"))
        self.assertIn("Glare", found("光暈"))
        self.assertIn("映射範圍", found("remap"))

    def test_add_menu_search_lists_the_choices_of_a_menu_and_makes_the_node_with_it(self):
        ed = self.make()
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        asked = []
        ed.addRequested.connect(lambda *a: asked.append(a[1]))
        ed.add_menu(QPointF(5, 6), QPoint(0, 0))
        menu = menus[0]
        menu.search.setText("floor")
        shown = [menu.results.item(i).text() for i in range(menu.results.count())]
        self.assertTrue(any(t.startswith("數學 ▸ 向下取整") for t in shown), shown)
        self.assertTrue(any(t.startswith("向量數學 ▸ 向下取整") for t in shown), shown)
        menu.search.returnPressed.emit()                                       # (the first: the Math node's)
        self.assertEqual((asked[-1]["ref"], asked[-1]["set"]), ("builtin:nodes/math", {"op": "向下取整"}))
        menu.search.setText("add")
        shown = [menu.results.item(i).text() for i in range(menu.results.count())]
        self.assertTrue(any(t.startswith("混合") for t in shown) and any(t.startswith("數學 ▸ 相加") for t in shown), shown)

    def test_search_puts_the_best_fit_first_and_lists_a_node_once(self):
        ed = self.make()
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(5, 6), QPoint(0, 0))
        menu = menus[0]
        menu.search.setText("mul")
        shown = [menu.results.item(i).text().split("　")[0] for i in range(menu.results.count())]
        self.assertTrue(shown[0].endswith("相乘"), shown)                      # (the choice named multiply, before the nodes only called so)
        self.assertEqual(len(shown), len(set(shown)), shown)                  # (a node in two menus: once)
        menu.search.setText("blur")
        self.assertEqual(menu.results.item(0).text().split("　")[0], "模糊")

    def test_clearing_the_search_brings_the_categories_back(self):
        ed = self.make()
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(5, 6), QPoint(0, 0))
        menu = menus[0]
        menu.show()
        APP.processEvents()
        menu.search.setText("blur")
        self.assertFalse(menu.results.isHidden())
        menu.search.setText("")
        APP.processEvents()
        self.assertTrue(menu.results.isHidden())                               # (it was left up over the categories)
        menu.search.setText("mul")
        self.assertFalse(menu.results.isHidden())
        menu.close()

    def test_menu_presets_are_in_the_order_of_the_menus(self):
        from kiasecut import nodemenu
        for ref, (param, english) in nodemenu.PRESETS.items():
            q = next(q for q in fx.get("builtin:" + ref).params if q.name == param)
            self.assertEqual(len(q.items), len(english.split("|")), ref)

    def test_search_results_are_a_scrolling_list_and_the_arrow_keys_move_along_it(self):
        ed = self.make()
        asked = []
        ed.addRequested.connect(lambda *a: asked.append(a[1]))
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu(QPointF(0, 0), QPoint(0, 0))
        menu = menus[0]
        menu.show()
        menu.search.setText("b")
        res = menu.results
        self.assertGreater(res.count(), 20)
        self.assertLess(res.height(), 500)                                  # (the list scrolls: the menu is not as tall as the matches)
        self.assertEqual(res.currentRow(), 0)
        QTest.keyClick(menu.search, Qt.Key_Down)
        self.assertEqual(res.currentRow(), 1)
        QTest.keyClick(menu.search, Qt.Key_Up)
        QTest.keyClick(menu.search, Qt.Key_Up)
        self.assertEqual(res.currentRow(), 0)
        menu.search.returnPressed.emit()
        self.assertEqual(len(asked), 1)

    def test_frame_carries_nodes_and_is_sized(self):
        def add(e):
            g = e["graph"]
            ng.add_node(g, {"type": ng.FRAME, "w": 300.0, "h": 200.0, "label": "框", "text": "", "color": "gray"}, -300, -300)
            g["nodes"]["input"]["x"], g["nodes"]["input"]["y"] = -250.0, -250.0
        ed = self.make(add)
        fid = next(i for i, n in ed.graph["nodes"].items() if n["type"] == ng.FRAME)
        moves, edits = [], []
        ed.moveRequested.connect(lambda eid, m: moves.append(m))
        ed.frameEdited.connect(lambda *a: edits.append(a[1:]))
        v = ed.view
        a = v.mapFromScene(QPointF(-290, -200))                    # empty part of the frame, not on the node
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(v.viewport(), a + QPoint(30, 20))
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, a + QPoint(30, 20))
        self.assertIn(fid, moves[-1])
        self.assertIn("input", moves[-1])                         # the node inside went along
        self.assertNotIn("output", moves[-1])
        g = v.mapFromScene(v.items_by_id[fid].mapToScene(QPointF(295, 195)))
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, g)
        QTest.mouseMove(v.viewport(), g + QPoint(40, 30))
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, g + QPoint(40, 30))
        self.assertEqual(edits[-1][0], fid)
        self.assertGreater(edits[-1][1]["w"], 300)

    def test_align_and_arrange(self):
        def add(e):
            g = e["graph"]
            made.append(ng.add_node(g, {"type": "reroute"}, 100, 60))
            g["nodes"]["input"]["x"], g["nodes"]["input"]["y"] = 0.0, 0.0
        made = []
        ed = self.make(add)
        rid = made[0]
        moves = []
        ed.moveRequested.connect(lambda eid, m: moves.append(m))
        ed.select("input")
        ed.view.items_by_id[rid].setSelected(True)
        ed.align("left")
        self.assertAlmostEqual(moves[-1][rid][0], 0.0, delta=0.5)
        ed.arrange()
        xs = [moves[-1][i][0] for i in moves[-1]]
        self.assertTrue(xs)
        self.assertEqual(ng.depths(ed.graph)["output"], 1)

    def test_copy_paste(self):
        ed = self.make()
        got = []
        ed.pasteRequested.connect(lambda *a: got.append(a))
        ed.select("input")
        ed.copy_selected()
        ed.paste_here(QPointF(10, 20))
        eid, pack, x, y = got[0]
        self.assertEqual(list(pack["nodes"]), ["input"])
        self.assertEqual((x, y), (10, 20))

    def test_ctrl_shift_click_steps_the_preview_along_the_outputs(self):
        def add(e):
            made.append(ng.add_node(e["graph"], {"type": "filter", "ref": "builtin:nodes/separate_color"}, 200, 40))
            e["params"].update(ng.default_params(e["graph"]))
        made = []
        ed = self.make(add)
        sep = made[0]
        asked = []
        ed.viewerRequested.connect(lambda *a: asked.append(a[1:]))
        self.assertEqual([o for o, _ in ng.outputs(ed.graph["nodes"][sep])], ["c1", "c2", "c3", "a"])
        it = ed.view.items_by_id[sep]
        self.assertEqual([o for o, _ in it.outputs()], ["c1", "c2", "c3", "a"])
        at = ed.view.mapFromScene(it.mapToScene(QPointF(60, 60)))
        mods = Qt.ControlModifier | Qt.ShiftModifier
        QTest.mouseClick(ed.view.viewport(), Qt.LeftButton, mods, at)
        self.assertEqual(asked[-1], (sep, "c1"))
        ed.graph["nodes"]["v"] = {"type": ng.VIEWER, "x": 0.0, "y": 0.0}
        ed.graph["links"].append({"from": sep, "to": "v", "socket": "src", "out": "c3"})
        QTest.mouseClick(ed.view.viewport(), Qt.LeftButton, mods, at)
        self.assertEqual(asked[-1], (sep, "a"))
        ed.graph["links"][-1]["out"] = "a"
        QTest.mouseClick(ed.view.viewport(), Qt.LeftButton, mods, at)
        self.assertEqual(asked[-1], ("", ""))

    def test_link_from_a_named_output_keeps_its_name(self):
        def add(e):
            made.append(ng.add_node(e["graph"], {"type": "filter", "ref": "builtin:nodes/separate_color"}, 200, 40))
            ng.connect(e["graph"], made[0], "output", "src", "c3")
            e["params"].update(ng.default_params(e["graph"]))
        made = []
        ed = self.make(add)
        self.assertEqual([l[4] for l in ed.view.link_items if l[1] == made[0]], ["c3"])

    def test_curve_and_gradient_fields_are_drawn_and_edited_in_the_node(self):
        import tempfile
        d = tempfile.mkdtemp()
        path = os.path.join(d, "curvy.glsl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("// @filter 曲線測試\n// @param c curve 0,0,1,1 \"曲線\"\n// @param g gradient 0:#000000,1:#ffffff \"漸層\"\n"
                    "vec4 effect(vec2 uv) { return src(uv) * curve_ease(c, uv.x); }\n")
        made = []

        def add(e):
            made.append(ng.add_node(e["graph"], {"type": "filter", "ref": path}, 300, 40))
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(add)
        nid = made[0]
        it = ed.view.items_by_id[nid]
        plots = [r for r in it.rows if r["kind"] == "plot"]
        self.assertEqual([r["p"].type for r in plots], ["curve", "gradient"])
        self.assertGreater(plots[0]["h"], plots[1]["h"])
        got = []
        ed.paramEdited.connect(lambda *a: got.append(a))
        self.assertEqual([q.name for q, _w in it.inline], ["c", "g"])             # (both are edited right in the node)
        grad = dict((q.name, w) for q, w in it.inline)["g"]
        grad.bar.committed.emit([[0.0, [1, 0, 0, 1]], [1.0, [0, 0, 1, 1]]])
        self.assertEqual(got[-1][1], nid + ".g")

    def test_what_a_ramp_in_a_node_opens_is_not_cut_by_the_node(self):
        from kiasecut.ui import inplace
        made = []

        def add(e):
            made.append(ng.add_node(e["graph"], {"type": "filter", "ref": "builtin:blender_color_ramp"}, 300, 40))
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(add)
        it = ed.view.items_by_id[made[0]]
        w, = [w for q, w in it.inline if q.type == "gradient"]
        self.assertIs(inplace.real_window(w), ed.window())
        ed.view.centerOn(it)
        r = inplace.window_rect(w.color, w.color.rect())
        win = ed.window().rect()
        self.assertTrue(win.contains(r.center()))
        self.assertIs(inplace.real_window(ed), ed.window())

    def test_ramp_drag_is_live_and_its_end_is_the_edit(self):
        from kiasecut.ui.gradientbar import GradientEditor
        made = []

        def add(e):
            made.append(ng.add_node(e["graph"], {"type": "filter", "ref": "builtin:blender_color_ramp"}, 300, 40))
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(add)
        nid = made[0]
        it = ed.view.items_by_id[nid]
        live, done = [], []
        ed.paramLive.connect(lambda *a: live.append(a))
        ed.paramEdited.connect(lambda *a: done.append(a))
        w, = [w for q, w in it.inline if q.type == "gradient"]
        self.assertIsInstance(w, GradientEditor)
        stops = [[0.0, [1, 0, 0, 1]], [0.4, [0, 1, 0, 1]], [1.0, [0, 0, 1, 1]]]
        w.bar.changed.emit(stops)                                    # (dragging)
        self.assertEqual((len(live), len(done)), (1, 0))
        self.assertEqual(live[-1][2], nid + ".ramp")
        self.assertEqual(ed.params[nid + ".ramp"], stops)           # (the node's own picture follows)
        w.bar.committed.emit(stops)                                  # (let go)
        self.assertEqual(len(done), 1)

    def test_thumbnails_row_per_output(self):
        def add(e):
            made.append(ng.add_node(e["graph"], {"type": "filter", "ref": "builtin:nodes/separate_color"}, 200, 40))
            e["params"].update(ng.default_params(e["graph"]))
        made = []
        ed = self.make(add)
        asked = []
        ed.thumbsToggled.connect(asked.append)
        before = ed.view.items_by_id[made[0]].h
        ed.set_show_thumbs(True)
        self.assertEqual(asked, [True])
        it = ed.view.items_by_id[made[0]]
        self.assertEqual([r["p"] for r in it.rows if r["kind"] == "thumb"], ["c1", "c2", "c3", "a"])
        self.assertGreater(it.h, before)
        self.assertEqual([r for r in ed.view.items_by_id["output"].rows if r["kind"] == "thumb"], [])
        ed.set_thumbs({"e1": {made[0]: {"c1": (2, 2, bytes([255]) * 16)}}})
        self.assertEqual(ed.thumb_image(made[0], "c1").width(), 2)
        self.assertIsNone(ed.thumb_image(made[0], "a"))

    def grouped(self):
        made = {}

        def add(e):
            g = e["graph"]
            made["a"] = ng.add_node(g, {"type": "filter", "ref": "builtin:nodes/math"}, 100, 0)
            ng.connect(g, "input", made["a"], "src")
            ng.connect(g, made["a"], "output", "src")
            made["g"] = ng.make_group(g, [made["a"]])
            e["params"].update(ng.default_params(g))
        return self.make(add), made

    def test_group_is_a_box_and_tab_goes_inside(self):
        ed, m = self.grouped()
        self.assertEqual(set(ed.view.items_by_id), {"input", "output", m["g"]})
        box = ed.view.items_by_id[m["g"]]
        self.assertEqual([r["socket"] for r in box.rows if r["kind"] == "image"], ["in1"])
        self.assertEqual([o for o, _ in box.outputs()], ["out1"])
        self.assertEqual(len(ed.view.link_items), 2)
        ed.select(m["g"])
        ed.tab()
        self.assertEqual(ed.level, m["g"])
        self.assertEqual(set(ed.view.items_by_id), {m["a"], "\0gin", "\0gout"})
        self.assertEqual({(a, b) for _ln, a, b, _s, _o in ed.view.link_items}, {("\0gin", m["a"]), (m["a"], "\0gout")})
        ed.tab()                                                      # nothing selected: out again
        self.assertEqual(ed.level, "")

    def test_links_to_a_groups_own_sockets_ask_for_group_ports(self):
        ed, m = self.grouped()
        asked, unplugged = [], []
        ed.groupPortRequested.connect(lambda *a: asked.append(a[1:]))
        ed.groupUnplugRequested.connect(lambda *a: unplugged.append(a[1:]))
        ed.enter(m["g"])
        v = ed.view
        # a new group input: drag out of the empty socket of 群組輸入 onto the member's main picture socket
        ghost = v.items_by_id["\0gin"].output_pos(fx_ghost())
        ed.drop_link("\0gin", fx_ghost(), None, ("in", m["a"], "src"), ghost, QPoint(0, 0))
        self.assertEqual(asked[-1], (m["g"], m["a"], "src", None, "", "", ""))
        # a member's output onto the empty socket of 群組輸出: a new group output
        ed.drop_link(m["a"], "", None, ("in", "\0gout", NEW_SOCKET), ghost, QPoint(0, 0))
        self.assertEqual(asked[-1], (m["g"], m["a"], "", "", "", "", ""))
        # onto an existing one: that output
        ed.drop_link(m["a"], "", None, ("in", "\0gout", "out1"), ghost, QPoint(0, 0))
        self.assertEqual(asked[-1][4], "out1")
        # a link of the group's input let go in the empty: unplugged
        ed.drop_link("\0gin", "in1", (m["a"], "src"), None, ghost, QPoint(0, 0))
        self.assertEqual(unplugged[-1], (m["g"], m["a"], "src", None))

    def test_ctrl_g_and_ctrl_alt_g(self):
        ed = self.make()
        asked = []
        ed.groupRequested.connect(lambda *a: asked.append(("g",) + a[1:]))
        ed.ungroupRequested.connect(lambda *a: asked.append(("u",) + a[1:]))
        ed.select("input")
        QTest.keyClick(ed.view, Qt.Key_G, Qt.ControlModifier)
        self.assertEqual(asked[-1], ("g", ["input"]))
        ed2, m = self.grouped()
        ung = []
        ed2.ungroupRequested.connect(lambda *a: ung.append(a[1:]))
        ed2.select(m["g"])
        QTest.keyClick(ed2.view, Qt.Key_G, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(ung, [(m["g"],)])
        self.assertTrue(ed.view.claims(Qt.Key_Tab, Qt.NoModifier))
        self.assertTrue(ed.view.claims(Qt.Key_G, Qt.ControlModifier))

    def test_shift_right_drag_puts_bends_in_links(self):
        ed = self.make()
        got = []
        ed.rerouteRequested.connect(lambda *a: got.append(a))
        a = ed.view.items_by_id["input"].output_pos()
        b = ed.view.items_by_id["output"].input_pos("src")
        mid = (a + b) / 2
        v = ed.view
        p0, p1 = v.mapFromScene(mid + QPointF(0, -40)), v.mapFromScene(mid + QPointF(0, 40))
        QTest.mousePress(v.viewport(), Qt.RightButton, Qt.ShiftModifier, p0)
        QTest.mouseMove(v.viewport(), v.mapFromScene(mid))
        QTest.mouseMove(v.viewport(), p1)
        QTest.mouseRelease(v.viewport(), Qt.RightButton, Qt.ShiftModifier, p1)
        self.assertEqual(len(got), 1)
        (x, y, src, dst, sock, out), = got[0][1]
        self.assertEqual((src, dst, sock, out), ("input", "output", "src", ""))
        self.assertAlmostEqual(x + 15, mid.x(), delta=6)

    def test_node_dropped_on_a_link_is_inserted(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, -60, 160)
        ed = self.make(build)
        got, moved = [], []
        ed.insertRequested.connect(lambda *a: got.append(a))
        ed.moveRequested.connect(lambda *a: moved.append(a))
        a = ed.view.items_by_id["input"].output_pos()
        b = ed.view.items_by_id["output"].input_pos("src")
        it = ed.view.items_by_id["math1"]
        grab = it.mapToScene(40, 12)
        new_pos = (a + b) / 2 - QPointF(105, 30)                        # (the node's box across the middle of the link)
        target = grab + (new_pos - it.pos())
        self.drag(ed, grab, target)
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0][0:2] + got[0][4:], ("e1", "math1", "input", "output", "src", ""))
        self.assertEqual(len(moved), 1, moved)                           # (the nodes after it make room: a step of its own)
        self.assertEqual(list(moved[0][1]), ["output"])
        self.assertGreater(moved[0][1]["output"][0], ed.view.items_by_id["output"].pos().x())

    def test_alt_held_the_node_is_not_inserted_and_the_link_is_lit_faintly(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, -60, 160)
        ed = self.make(build)
        got, moved = [], []
        ed.insertRequested.connect(lambda *a: got.append(a))
        ed.moveRequested.connect(lambda *a: moved.append(a))
        v = ed.view
        a, b = v.items_by_id["input"].output_pos(), v.items_by_id["output"].input_pos("src")
        it = v.items_by_id["math1"]
        grab = it.mapToScene(40, 12)
        target = grab + ((a + b) / 2 - QPointF(105, 30) - it.pos())
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(grab))
        QTest.mouseMove(v.viewport(), v.mapFromScene(target))
        self.assertIsNotNone(v.over)
        self.assertEqual(v.over[0].pen().color().alpha(), 255)
        v._hover_link(True)                                              # (Alt taken up)
        self.assertTrue(v.over_off)
        self.assertLess(v.over[0].pen().color().alpha(), 128)
        v._hover_link(False)
        self.assertEqual(v.over[0].pen().color().alpha(), 255)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.AltModifier, v.mapFromScene(target))
        self.assertEqual(got, [])
        self.assertEqual([list(m[1]) for m in moved], [["math1"]])       # (only moved)

    def test_a_node_no_input_of_which_takes_the_link_is_not_offered_it(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": "text"}, -60, 160)
        ed = self.make(build)
        got = []
        ed.insertRequested.connect(lambda *a: got.append(a))
        v = ed.view
        a, b = v.items_by_id["input"].output_pos(), v.items_by_id["output"].input_pos("src")
        nid = next(i for i, n in ed.graph["nodes"].items() if n.get("kind") == "text")
        it = v.items_by_id[nid]
        grab = it.mapToScene(40, 12)
        target = grab + ((a + b) / 2 - QPointF(105, 30) - it.pos())
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(grab))
        QTest.mouseMove(v.viewport(), v.mapFromScene(target))
        self.assertIsNone(v.over)                                        # (the link is not lit: a picture does not go into words)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(target))
        self.assertEqual(got, [])

    def test_a_value_node_lights_a_link_of_its_kind(self):
        made = {}

        def build(e):
            g = e["graph"]
            made["s"] = ng.add_node(g, {"type": ng.STRING, "value": "ab"}, -400, 300)
            made["t"] = ng.add_node(g, {"type": ng.SOURCE, "kind": "text"}, 200, 300)
            ng.connect(g, made["s"], made["t"], ng.TEXT_SOCKET)
            made["r"] = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/str_repeat"}, -60, 600)
        ed = self.make(build)
        got = []
        ed.insertRequested.connect(lambda *a: got.append(a))
        v = ed.view
        a, b = v.items_by_id[made["s"]].output_pos(), v.items_by_id[made["t"]].input_pos(ng.TEXT_SOCKET)
        it = v.items_by_id[made["r"]]
        grab = it.mapToScene(40, 12)
        target = grab + ((a + b) / 2 - QPointF(it.w / 2, 30) - it.pos())
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(grab))
        QTest.mouseMove(v.viewport(), v.mapFromScene(target))
        self.assertIsNotNone(v.over)                                     # (重複字串 on a link of words: lit)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(target))
        self.assertEqual(len(got), 1)

    def test_a_dragged_link_dims_the_sockets_it_would_be_red_at(self):
        made = {}

        def build(e):
            made["t"] = ng.add_node(e["graph"], {"type": ng.SOURCE, "kind": "text"}, 200, 300)
            made["x"] = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/exposure"}, 200, -300)
        ed = self.make(build)
        v = ed.view
        start = v.items_by_id["input"].output_pos()
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(start))
        QTest.mouseMove(v.viewport(), v.mapFromScene(start + QPointF(60, 40)))
        self.assertIsNotNone(v.rubber)
        dim = v._unfit()
        self.assertIn(v.items_by_id[made["t"]].input_pos(ng.TEXT_SOCKET), dim)      # (a picture does not go into words)
        self.assertNotIn(v.items_by_id[made["x"]].input_pos("src"), dim)
        self.assertTrue(v.cancel_drag())                                  # (let go in the empty would open the add menu)
        self.assertIsNone(v.link_fit)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(start + QPointF(60, 40)))

    def test_a_loop_zones_sockets_take_the_colour_of_what_is_linked_in(self):
        from kiasecut.ui.node_style import SOCKET_COLORS
        made = {}

        def build(e):
            g = e["graph"]
            made["a"], made["b"] = ng.add_zone(g, {"type": ng.FILTER, "ref": ng.LOOP_IN}, 0, 200)
            made["s"] = ng.add_node(g, {"type": ng.STRING, "value": "x"}, -200, 200)
        ed = self.make(build)
        a, b = ed.view.items_by_id[made["a"]], ed.view.items_by_id[made["b"]]
        self.assertEqual([a.in_colour("src"), a.out_colour("element"), b.out_colour("")], [SOCKET_COLORS["other"]] * 3)     # (nothing linked: takes anything)
        ng.connect(ed.graph, made["s"], made["a"], "src")
        ed.view.colour_links()
        self.assertEqual([a.in_colour("src"), a.out_colour("element"), a.out_colour("prev"), b.in_colour("src"), b.out_colour("")],
                         [SOCKET_COLORS["string"]] * 5)
        self.assertEqual(a.out_colour("index"), SOCKET_COLORS["int"])

    def test_constant_has_no_picture_input_and_cannot_be_dropped_on_a_link(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/value"}, -60, 160)
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, -60, 300)
        ed = self.make(build)
        self.assertFalse([r for r in ed.view.items_by_id["value1"].rows if r["socket"] == "src"])
        self.assertTrue([r for r in ed.view.items_by_id["math1"].rows if r["socket"] == "src"])

    def test_string_and_font_nodes_take_a_parameter_at_their_own_socket(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.STRING, "value": "x"}, -60, 160)
            ng.add_node(e["graph"], {"type": ng.FONT, "value": ""}, -60, 300)
        ed = self.make(build)
        for nid in ("string1", "font1"):
            it = ed.view.items_by_id[nid]
            self.assertEqual([r["socket"] for r in it.rows if r["socket"]], [ng.WORD_VALUE])
            self.assertIn(ng.WORD_VALUE, dict(it.sockets()))
            self.assertEqual(it.in_shape(ng.WORD_VALUE), "single")

    def test_curve_editor_follows_the_width_while_dragged(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/curve"}, -60, 160)
        ed = self.make(build)
        it = ed.view.items_by_id["curve1"]
        self.assertTrue(it.proxies)
        w0 = it.proxies[0][0].geometry().width()
        it.sizing = (0.0, it.w)
        ev = type("E", (), {"scenePos": lambda s: QPointF(60, 0), "modifiers": lambda s: Qt.NoModifier})()
        it.mouseMoveEvent(ev)
        self.assertGreater(it.w, w0 + 20)                                # (the grid may round it)
        self.assertEqual(it.proxies[0][0].geometry().width(), it.w - 20)

    def test_link_let_go_in_the_empty_asks_for_a_node(self):
        ed = self.make()
        asked = []
        ed.add_menu = lambda pos, gpos, link=None: asked.append(link)
        out = ed.view.items_by_id["input"].output_pos()
        self.drag(ed, out, out + QPointF(40, 220))
        self.assertEqual(asked, [("input", "")])

    def test_window_shortcuts_do_not_take_the_editors_keys(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        ed = self.make()
        for key, mods in ((Qt.Key_X, Qt.ControlModifier), (Qt.Key_X, Qt.NoModifier), (Qt.Key_Delete, Qt.NoModifier),
                          (Qt.Key_M, Qt.NoModifier), (Qt.Key_Home, Qt.NoModifier), (Qt.Key_A, Qt.ShiftModifier),
                          (Qt.Key_D, Qt.ShiftModifier), (Qt.Key_A, Qt.NoModifier), (Qt.Key_D, Qt.ControlModifier)):
            e = QKeyEvent(QEvent.ShortcutOverride, key, mods)
            e.ignore()
            ed.view.event(e)
            self.assertTrue(e.isAccepted(), (key, mods))
        e = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_Z, Qt.ControlModifier)       # (undo stays the window's)
        e.ignore()
        ed.view.event(e)
        self.assertFalse(e.isAccepted())

    def test_ctrl_d_deselects_the_nodes(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        ed = self.make()
        QTest.keyClick(ed.view, Qt.Key_A)
        self.assertTrue(ed.selected())
        QTest.keyClick(ed.view, Qt.Key_D, Qt.ControlModifier)
        self.assertEqual(ed.selected(), [])

    def test_edge_widens_a_node(self):
        ed = self.make()
        got = []
        ed.widthEdited.connect(lambda eid, nid, w: got.append((nid, w)))
        it = ed.view.items_by_id["output"]
        w0 = it.w
        v = ed.view
        v.snap = False
        a = it.mapToScene(QPointF(w0 - 3, 40))
        self.drag(ed, a, a + QPointF(60, 0))
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(it.w, w0 + 60, delta=3)           # (the view's zoom rounds the drag)
        self.assertEqual(got[0], ("output", it.w))
        b = it.mapToScene(QPointF(it.w - 3, 40))
        self.drag(ed, b, b - QPointF(500, 0))
        self.assertEqual(it.w, 140.0)                            # (narrowest)

    def test_widening_snaps_the_right_edge_to_the_grid(self):
        from kiasecut.ui import node_editor
        ed = self.make()
        got = []
        ed.widthEdited.connect(lambda eid, nid, w: got.append((nid, w)))
        it = ed.view.items_by_id["output"]
        a = it.mapToScene(QPointF(it.w - 3, 40))
        self.drag(ed, a, a + QPointF(37, 0))
        self.assertEqual((it.pos().x() + it.w) % node_editor.GRID, 0)
        self.assertEqual(got[-1], ("output", it.w))

    def test_new_nodes_stick_to_the_pointer_till_a_click(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 150)
        ed = self.make(build)
        v = ed.view
        moved, gone = [], []
        ed.moveRequested.connect(lambda eid, m: moved.append(m))
        ed.removeRequested.connect(lambda eid, ids: gone.append(ids))
        ed.carry(["math1"])
        self.assertIsNotNone(v.carrying)
        at = v.items_by_id["math1"].pos()
        v._carry_to(QPointF(500, 400), False)                        # (the pointer moves, no button: the nodes follow)
        self.assertNotEqual(v.items_by_id["math1"].pos(), at)
        self.assertEqual(v.items_by_id["math1"].pos().x() % 20, 0)   # (and snap to the grid)
        QTest.mouseClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(200, 160))
        self.assertIsNone(v.carrying)
        self.assertEqual(list(moved[-1]), ["math1"])                 # (put down: one move)
        ed.carry(["math1"])                                          # Esc takes an added node back
        QTest.keyClick(v, Qt.Key_Escape)
        self.assertEqual(gone, [["math1"]])
        ed.carry(["math1"], remove=False)                            # (a duplicate stays where it was made)
        QTest.keyClick(v, Qt.Key_Escape)
        self.assertEqual(gone, [["math1"]])
        self.assertIsNone(v.carrying)

    def test_g_grabs_the_selected_nodes_by_how_far_the_pointer_goes(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 160)
        ed = self.make(build)
        v = ed.view
        moved, gone = [], []
        ed.moveRequested.connect(lambda eid, m: moved.append(m))
        ed.removeRequested.connect(lambda eid, ids: gone.append(ids))
        ed.select("math1")
        QTest.keyClick(v, Qt.Key_G)
        self.assertIsNotNone(v.carrying)
        self.assertTrue(v.wrap.on)                                   # (endless: the pointer wraps at the edges)
        it = v.items_by_id["math1"]
        at = it.pos()
        here = v.mapToScene(v.mapFromGlobal(v.cursor().pos()))
        v._carry_to(here, False)                                     # (the pointer has not moved: nothing jumps)
        self.assertEqual(it.pos().x() % 20, 0)
        self.assertLess((it.pos() - at).manhattanLength(), 20)
        v._carry_to(here + QPointF(100, 60), False)
        self.assertGreater(it.pos().x(), at.x() + 60)
        QTest.keyClick(v, Qt.Key_Return)                             # Enter keeps it where it is
        self.assertIsNone(v.carrying)
        self.assertFalse(v.wrap.on)
        self.assertEqual(list(moved[-1]), ["math1"])
        QTest.keyClick(v, Qt.Key_G)
        v._carry_to(here + QPointF(400, 200), False)
        QTest.keyClick(v, Qt.Key_Escape)                             # Esc puts it back, and it was not taken away
        self.assertEqual(gone, [])
        self.assertEqual(it.pos(), QPointF(*moved[-1]["math1"]))

    def test_n_opens_the_parameter_panel_and_its_fields_send_edits(self):
        def build(e):
            m = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 160)
            n = ng.add_node(e["graph"], {"type": ng.PARAMS}, 0, 160)
            ng.expose(e["graph"], e["params"], n, m, "param:value")
        ed = self.make(build)
        self.assertTrue(ed.panel.isVisible())                        # (open by default)
        QTest.keyClick(ed.view, Qt.Key_N)
        self.assertFalse(ed.panel.isVisible())
        QTest.keyClick(ed.view, Qt.Key_N)
        self.assertTrue(ed.panel.isVisible())
        self.assertTrue(ed.panel_btn.isChecked())
        edited, moved, gone = [], [], []
        ed.exposedEdited.connect(lambda eid, name, f: edited.append((name, f)))
        ed.exposedMoved.connect(lambda eid, name, d: moved.append((name, d)))
        ed.removeExposedRequested.connect(lambda eid, name: gone.append(name))
        name = ng.exposed(ed.graph)[0]["name"]
        boxes = ed.panel.findChildren(QLineEdit)
        boxes[0].setText("力度")
        boxes[0].editingFinished.emit()
        self.assertEqual(edited[-1], (name, {"label": "力度"}))
        from PySide6.QtWidgets import QDoubleSpinBox, QPushButton
        spins = ed.panel.findChildren(QDoubleSpinBox)
        self.assertEqual(len(spins), 3)                              # (最小 / 最大 / 預設)
        spins[1].setValue(5)
        spins[1].editingFinished.emit()
        self.assertEqual(edited[-1], (name, {"hi": 5.0}))
        buttons = {b.text(): b for b in ed.panel.findChildren(QPushButton)}
        buttons["✕"].click()
        self.assertEqual(gone, [name])
        QTest.keyClick(ed.view, Qt.Key_N)
        self.assertFalse(ed.panel.isVisible())

    def test_a_node_dragged_by_its_body_is_an_endless_drag(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 300, 160)
        ed = self.make(build)
        v = ed.view
        moved = []
        ed.moveRequested.connect(lambda eid, m: moved.append(m))
        it = v.items_by_id["math1"]
        at = it.mapToScene(QPointF(it.w / 2, 4))                      # (its head)
        pa = v.mapFromScene(at)
        QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, pa)
        QTest.mouseMove(v.viewport(), pa + QPoint(60, 40))
        self.assertTrue(v.wrap.on)
        QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, pa + QPoint(60, 40))
        self.assertFalse(v.wrap.on)
        self.assertEqual(list(moved[-1]), ["math1"])

    def test_the_head_widens_a_node_from_its_right_edge_too(self):
        ed = self.make()
        it = ed.view.items_by_id["output"]
        self.assertTrue(it.edge_at(QPointF(it.w - 2, 4)))
        self.assertFalse(it.edge_at(QPointF(it.w / 2, 4)))

    def test_width_is_kept(self):
        def g(e):
            e["graph"]["nodes"]["output"]["width"] = 300.0
        ed = self.make(g)
        self.assertEqual(ed.view.items_by_id["output"].w, 300.0)

    def test_typing_goes_past_the_range_dragging_does_not(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:blender_glare"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        it = ed.view.items_by_id["builtin_blender_glare1"]
        row = next(r for r in it.rows if r["socket"] == "param:sun_position")
        ed.set_number("builtin_blender_glare1", row, 0, -1.0)                     # typed: no limit
        self.assertEqual(ed.params["builtin_blender_glare1.sun_position"][0], -1.0)
        ed.set_number("builtin_blender_glare1", row, 1, 5.0, final=False)         # dragged: the soft range
        self.assertEqual(ed.params["builtin_blender_glare1.sun_position"][1], 1.0)

    def test_media_nodes_choose_their_picture_inside_the_node(self):
        ed = self.make()
        nid = ng.add_node(ed.graph, {"type": ng.SOURCE, "kind": "image"}, 0, 100)
        kid = ng.add_node(ed.graph, {"type": ng.SOURCE, "kind": "compound"}, 0, 300)
        ed.sources[nid] = {"kind": "image"}
        ed.sources[kid] = {"kind": "compound"}
        ed.set_media([("/m/a.png", "貓")], [], [("k1", "片頭")])
        ed.rebuild()
        item = ed.view.items_by_id[nid]
        row = next(r for r in item.rows if r["kind"] == "media")
        self.assertEqual((row["label"], ed.media_name("image", ed.sources[nid])), ("圖片", ""))
        ed.sources[nid]["image"] = "/m/a.png"
        ed.sources[kid]["compound_id"] = "k1"
        self.assertEqual((ed.media_name("image", ed.sources[nid]), ed.media_name("compound", ed.sources[kid])), ("貓", "片頭"))
        ed.sources[nid]["image"] = "/gone/b.png"
        self.assertEqual(ed.media_name("image", ed.sources[nid]), "b.png")
        menus, got = [], []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.mediaChosen.connect(lambda *a: got.append(a))
        ed.field_clicked(item, row, 0, QPoint(0, 0))
        self.assertEqual([a.text() for a in menus[0].actions() if a.text()], ["貓", "瀏覽圖片檔…"])
        menus[0].actions()[0].trigger()
        self.assertEqual(got, [(ed.eid, nid, "/m/a.png")])

    def test_a_compound_node_has_a_read_time_tick(self):
        ed = self.make()
        kid = ng.add_node(ed.graph, {"type": ng.SOURCE, "kind": "compound"}, 0, 300)
        pic = ng.add_node(ed.graph, {"type": ng.SOURCE, "kind": "image"}, 0, 100)
        ed.sources[kid] = {"kind": "compound"}
        ed.sources[pic] = {"kind": "image"}
        ed.rebuild()
        self.assertEqual([r["label"] for r in ed.view.items_by_id[kid].rows if r["kind"] == "live"], ["讀取時間"])
        self.assertEqual([r for r in ed.view.items_by_id[pic].rows if r["kind"] == "live"], [])
        got = []
        ed.liveToggled.connect(lambda *a: got.append(a))
        item = ed.view.items_by_id[kid]
        ed.field_clicked(item, next(r for r in item.rows if r["kind"] == "live"), 0, QPoint(0, 0))
        self.assertEqual(got, [(ed.eid, kid, True)])
        ed.sources[kid]["static_live"] = True
        ed.view.grab()                                                              # (it paints, ticked)
        ed.field_clicked(item, next(r for r in item.rows if r["kind"] == "live"), 0, QPoint(0, 0))
        self.assertEqual(got[-1], (ed.eid, kid, False))

    def test_shape_ratio_field_is_its_own(self):
        ed = self.make()
        nid = ng.add_node(ed.graph, {"type": ng.SOURCE, "kind": "shape", "asset": {"key": "ring", "family": "ellipse"}}, 0, 100)
        ed.params.update(ng.default_params(ed.graph))
        ed.sources[nid] = {"kind": "shape", "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0, "fit": 0.0}
        names = [p.name for p in ng.asset_def(ed.graph["nodes"][nid]).params + ng.place_params()]
        self.assertEqual(len(names), len(set(names)))                      # (no field shares a name with where it sits)
        self.assertIn("ratio", names)
        self.assertIn("fit", names)

    def test_gradient_picture_follows_the_ramps_choices(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:blender_color_ramp"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)
        key = "builtin_blender_color_ramp1."
        vals = ed.node_values("builtin_blender_color_ramp1")
        self.assertEqual(ed.view.items_by_id["builtin_blender_color_ramp1"].ramp_options(vals), (2, 0, 0))
        ed.params[key + "interp"] = "固定"
        ed.params[key + "mode"] = "HSV"
        opts = ed.view.items_by_id["builtin_blender_color_ramp1"].ramp_options(ed.node_values("builtin_blender_color_ramp1"))
        self.assertEqual(opts, (4, 1, 0))                                 # constant (the shader's 4), HSV (1)
        stops = [[0.0, [1, 0, 0, 1]], [1.0, [0, 0, 1, 1]]]
        self.assertEqual(fx.gradient_color(stops, 0.5, 4), [1, 0, 0, 1])    # constant: holds the left stop
        mid = fx.gradient_color(stops, 0.5, 2)
        self.assertAlmostEqual(mid[0], 0.5)

    def test_rows_follow_the_operation(self):
        def build(e):
            ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 150)
            e["params"].update(ng.default_params(e["graph"]))
        ed = self.make(build)

        def sockets():
            return [r["socket"] for r in ed.view.items_by_id["math1"].rows if r["socket"]]
        self.assertIn("b", sockets())                                  # (相加: A and B)
        self.assertNotIn("c", sockets())
        self.assertNotIn("param:value3", sockets())
        ed.params["math1.op"] = 4                                      # 乘加: C too
        ed.show_clip(clip_with(lambda e: None) | {"effects": [{"id": ed.eid, "filter": fx.GRAPH, "params": ed.params, "graph": ed.graph}]})
        self.assertIn("c", sockets())
        ed.params["math1.op"] = 9                                      # 絕對值: A alone
        ed.show_clip({"id": "c1", "type": "image", "effects": [{"id": ed.eid, "filter": fx.GRAPH, "params": ed.params, "graph": ed.graph}]})
        self.assertNotIn("b", sockets())
        self.assertNotIn("param:value", sockets())

    def test_a_selects_all(self):
        ed = self.make()
        QTest.keyClick(ed.view, Qt.Key_A)
        self.assertEqual(set(ed.selected()), {"input", "output"})

    def test_redraws_only_when_the_graph_changed(self):
        ed = self.make()
        item = ed.view.items_by_id["input"]
        ed.show_clip(clip_with())
        self.assertIs(ed.view.items_by_id["input"], item)

    def two_nodes(self):
        def add(e):
            g = e["graph"]
            a = ng.add_node(g, {"type": "filter", "ref": "builtin:nodes/math"}, 100, 0)
            b = ng.add_node(g, {"type": "filter", "ref": "builtin:nodes/math"}, 400, 0)
            ng.connect(g, "input", a, "src")
            ng.connect(g, a, "output", "src")
            e["params"].update(ng.default_params(g))
        return self.make(add)

    def right_click(self, ed, scene_pt):
        v = ed.view
        QTest.mouseClick(v.viewport(), Qt.RightButton, Qt.NoModifier, v.mapFromScene(scene_pt))

    def test_right_click_on_a_node_opens_its_menu_and_on_the_canvas_the_add_menu(self):
        ed = self.two_nodes()
        menus, adds = [], []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.add_menu = lambda *a, **k: adds.append(a)
        item = ed.view.items_by_id["math1"]
        self.right_click(ed, item.mapToScene(QPointF(item.w / 2, 10)))
        self.assertEqual(len(menus), 1)
        self.assertEqual(adds, [])
        texts = [a.text().partition("\t")[0] for a in menus[0].actions() if a.text()]
        for want in ("重新命名…", "建立副本", "建立群組", "加入框架", "刪除", "停用"):
            self.assertIn(want, texts)
        self.assertEqual(ed.selected(), ["math1"])                  # (the node under the pointer is selected)
        self.right_click(ed, QPointF(1500, 1500))
        self.assertEqual(len(menus), 1)
        self.assertEqual(len(adds), 1)

    def test_the_node_menu_acts_on_the_selection_and_runs_the_editors_actions(self):
        ed = self.two_nodes()
        got = []
        ed.duplicateRequested.connect(lambda *a: got.append(("dup",) + a))
        ed.removeRequested.connect(lambda *a: got.append(("rm",) + a))
        ed.groupRequested.connect(lambda *a: got.append(("grp",) + a))
        ed.muteRequested.connect(lambda *a: got.append(("mute",) + a))
        for i in ed.view.items_by_id.values():
            i.setSelected(i.nid in ("math1", "math2"))
        menus = []
        ed.popup = lambda menu, pos: menus.append(menu)
        ed.node_menu("math2", QPoint(0, 0))                          # (part of the selection: it stays)
        self.assertEqual(set(ed.selected()), {"math1", "math2"})
        by = {a.text().partition("\t")[0]: a for a in menus[0].actions() if a.text()}
        self.assertNotIn("重新命名…", by)
        for name in ("建立副本", "刪除", "建立群組", "停用"):
            by[name].trigger()
        self.assertEqual([g[0] for g in got], ["dup", "rm", "grp", "mute"])
        self.assertEqual(set(got[0][2]), {"math1", "math2"})
        self.assertEqual(got[3][3:], (True,))

    def test_a_group_has_its_own_entries_in_the_menu(self):
        ed, m = self.grouped()
        acts = [a for a in ed.node_menu_actions([m["g"]]) if a]
        texts = [a[0].partition("\t")[0] for a in acts]
        self.assertIn("解散群組", texts)
        self.assertIn("進入群組", texts)
        self.assertNotIn("停用", texts)

    def test_a_group_node_of_a_vfx_node_shows_its_users_and_can_become_single_user(self):
        from kiasecut import vfxtree
        ed, m = self.grouped()
        proj = {"vfx_nodes": {}, "compounds": {}, "tracks": []}
        owner = ed.clip["effects"][0]
        vid = vfxtree.bind(proj, owner, owner["params"], m["g"])
        ed.vfx_trees, ed.vfx_users = proj["vfx_nodes"], {vid: 1}
        texts = lambda: [a[0].partition("\t")[0] for a in ed.node_menu_actions([m["g"]]) if a]
        self.assertNotIn("設為獨立（不再共用）", texts())                      # (one user: nothing to part)
        ed.vfx_users = {vid: 2}
        self.assertIn("設為獨立（不再共用）", texts())
        asked = []
        ed.singleUserRequested.connect(lambda *a: asked.append(a))
        next(a for a in ed.node_menu_actions([m["g"]]) if a and a[0].startswith("設為獨立"))[1]()
        self.assertEqual(asked, [(ed.eid, m["g"])])
        ed.rebuild()
        item = ed.view.items_by_id[m["g"]]
        img = QImage(int(item.w), 40, QImage.Format_ARGB32)
        img.fill(QColor("#303030"))
        from PySide6.QtGui import QPainter
        p = QPainter(img)
        item.paint(p, __import__("PySide6.QtWidgets", fromlist=["QStyleOptionGraphicsItem"]).QStyleOptionGraphicsItem())
        p.end()
        right = [img.pixelColor(x, y) for x in range(int(item.w) - 26, int(item.w) - 6) for y in range(4, 16)]
        self.assertTrue(any(c.red() > 200 and c.green() > 200 for c in right))        # (the number's white text)

    def test_copying_a_group_node_takes_its_vfx_node_along(self):
        from kiasecut import vfxtree
        ed, m = self.grouped()
        proj = {"vfx_nodes": {}, "compounds": {}, "tracks": []}
        owner = ed.clip["effects"][0]
        vid = vfxtree.bind(proj, owner, owner["params"], m["g"])
        ed.vfx_trees = proj["vfx_nodes"]
        ed.select(m["g"])
        ed.copy_selected()
        from kiasecut.ui.node_editor import CLIPBOARD
        pack = CLIPBOARD["pack"]
        self.assertEqual(list(pack["nodes"]), [m["g"]])
        self.assertEqual(pack["nodes"][m["g"]]["vfx"], vid)
        self.assertEqual(list(pack["trees"]), [vid])

    def rename_box(self, ed):
        return ed.view.viewport().findChild(QLineEdit, "nodeRename")

    def test_double_click_on_a_head_renames_it_in_place(self):
        ed = self.two_nodes()
        names = []
        ed.nodeRenamed.connect(lambda *a: names.append(a))
        item = ed.view.items_by_id["math1"]
        v = ed.view
        QTest.mouseDClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(item.mapToScene(QPointF(item.w / 2, 10))))
        box = self.rename_box(ed)
        self.assertIsNotNone(box)
        self.assertEqual(box.text(), item.title)
        box.setText("  我的數學 ")
        QTest.keyClick(box, Qt.Key_Return)
        APP.processEvents()
        self.assertEqual(names, [(ed.eid, "math1", "我的數學")])
        self.assertIsNone(self.rename_box(ed))

    def test_escape_keeps_the_old_name_and_f2_starts_a_rename(self):
        ed = self.two_nodes()
        names = []
        ed.nodeRenamed.connect(lambda *a: names.append(a))
        ed.select("math1")
        QTest.keyClick(ed.view, Qt.Key_F2)
        box = self.rename_box(ed)
        self.assertIsNotNone(box)
        box.setText("x")
        QTest.keyClick(box, Qt.Key_Escape)
        APP.processEvents()
        self.assertEqual(names, [])
        self.assertIsNone(self.rename_box(ed))

    def test_double_click_on_the_body_of_a_group_still_enters_it(self):
        ed, m = self.grouped()
        item = ed.view.items_by_id[m["g"]]
        v = ed.view
        QTest.mouseDClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(item.mapToScene(QPointF(item.w / 2, 70))))
        self.assertEqual(ed.level, m["g"])

    def test_a_given_name_is_the_nodes_title_and_survives_copies(self):
        from kiasecut import edit
        ed = self.two_nodes()
        g = ed.graph
        g["nodes"]["math1"]["label"] = "我的數學"
        self.assertEqual(ng.shown_title(g["nodes"]["math1"]), "我的數學")
        made = ng.duplicate(g, ["math1"])
        self.assertEqual(g["nodes"][made["math1"]]["label"], "我的數學")
        pasted = ng.paste(g, ng.pack(g, ["math1"]), 0, 0)
        self.assertEqual(g["nodes"][pasted["math1"]]["label"], "我的數學")


class TabTests(unittest.TestCase):
    """The node editor's tabs: one per graph opened, as the timeline's."""

    def setUp(self):
        from kiasecut import edit
        from tests.test_edit import proj
        self.p = proj()
        self.edit = edit
        self.e1 = edit.add_effect(self.p, "c1", fx.GRAPH)
        self.e2 = edit.add_effect(self.p, "c2", fx.GRAPH)
        self.ed = NodeEditor()
        self.ed.resize(900, 500)
        self.ed.show()
        self.asked = []
        self.ed.tabRequested.connect(self.asked.append)

    def clip(self, cid):
        return self.edit.find(self.p, cid)[1]

    def test_every_graph_shown_gets_a_tab_and_each_keeps_its_own_view(self):
        ed = self.ed
        ed.show_clip(self.clip("c1"), self.e1["id"])
        self.assertEqual(ed.tab_bar.count(), 1)
        self.assertFalse(ed.tab_bar.tabButton(0, QTabBar.RightSide).isVisibleTo(ed.tab_bar.parent()))     # (one tab: no X)
        ed.view.resetTransform()
        ed.view.scale(2.0, 2.0)
        ed.view.centerOn(300, 200)
        ed.show_clip(self.clip("c2"), self.e2["id"])
        self.assertEqual(ed.tab_bar.count(), 2)
        self.assertEqual(ed.tab_bar.currentIndex(), 1)
        ed.view.resetTransform()
        ed.view.scale(0.5, 0.5)
        ed.show_clip(self.clip("c1"), self.e1["id"])                # (the first tab's graph again: its view comes back)
        self.assertEqual(ed.tab_bar.count(), 2)
        self.assertEqual(ed.tab_bar.currentIndex(), 0)
        self.assertAlmostEqual(ed.view.transform().m11(), 2.0, places=3)
        c = ed.view.mapToScene(ed.view.viewport().rect().center())
        self.assertAlmostEqual(c.x(), 300, delta=2)

    def test_a_click_asks_for_that_graph_and_closing_hides_only_the_tab(self):
        ed = self.ed
        ed.show_clip(self.clip("c1"), self.e1["id"])
        ed.show_clip(self.clip("c2"), self.e2["id"])
        k1 = ed.tab_bar.tabData(0)
        ed.tab_bar.setCurrentIndex(0)
        self.assertEqual(self.asked, [k1])
        self.asked.clear()
        ed.close_tab(k1)                                              # (not the shown one: just hidden)
        self.assertEqual(ed.tab_bar.count(), 1)
        self.assertEqual(self.asked, [])
        ed.show_clip(self.clip("c1"), self.e1["id"])                  # (shown again: its tab is back)
        self.assertEqual(ed.tab_bar.count(), 2)
        k2 = next(k for k in ed.tabs if k != ed.tab_key)
        ed.close_tab(ed.tab_key)                                      # (the shown one: the other is asked for)
        self.assertEqual(self.asked, [k2])
        ed.show_clip(self.clip("c2"), self.e2["id"])
        self.assertEqual(ed.tab_bar.count(), 1)
        ed.close_tab(ed.tab_key)                                      # (the last one stays)
        self.assertEqual(ed.tab_bar.count(), 1)
        self.assertEqual(len(self.p["tracks"][0]["clips"]), 2)

    def test_a_graph_that_is_gone_loses_its_tab_and_a_shared_one_is_one_tab(self):
        edit = self.edit
        vid = edit.vfx_from_effect(self.p, "c1", self.e1["id"], "光")
        use = edit.add_vfx_effect(self.p, "c2", vid)
        ed = self.ed
        ed.vfx_names = {vid: "光"}
        ed.show_clip(self.clip("c1"), self.e1["id"])
        ed.show_clip(self.clip("c2"), use["id"])
        self.assertEqual(ed.tab_bar.count(), 1)                       # (the same VFX Node on two clips: one tab)
        self.assertEqual(ed.tab_bar.tabText(0), "光")
        ed.set_tab_names({})
        self.assertEqual(ed.tabs, [])
        names = {"vfx:" + vid: "新名"}
        ed.set_tab_names(names)
        self.assertEqual(ed.tab_bar.tabText(0), "新名")

    def test_tabs_are_saved_with_the_view(self):
        ed = self.ed
        ed.show_clip(self.clip("c1"), self.e1["id"])
        ed.show_clip(self.clip("c2"), self.e2["id"])
        saved = json.loads(json.dumps(ed.view_state()))
        self.assertEqual(len(saved["tabs"]), 2)
        ed.reset_tabs()
        ed.set_tab_names({k: "x" for k in saved["tabs"]})
        ed.set_view_state(saved)
        self.assertEqual(ed.tabs, saved["tabs"])


class KeptPictureTests(unittest.TestCase):
    """A node is drawn once into a picture and that is put down frame after frame (NodeItem._paint_kept): it must show what
    drawing the node afresh would, and be drawn again whenever what the node shows changes."""

    def make(self):
        from kiasecut import edit
        ed, history, eff, ids, show = ShownClipTests.make(self)
        history.do("移動節點", edit.move_graph_nodes, "pic", eff()["id"],            # (side by side: made at one place, they hide one another)
                   {nid: (260.0 * i, 300.0) for i, nid in enumerate(ids.values())})
        show()
        return ed, history, eff, ids, show

    def shot(self, ed, kept):
        from kiasecut.ui import node_items
        was, node_items.KEEP = node_items.KEEP, kept
        try:
            APP.processEvents()
            return ed.view.grab().toImage().convertToFormat(QImage.Format_RGB32)
        finally:
            node_items.KEEP = was

    def differ(self, a, b):
        """How many pixels of two pictures differ by more than a little (text is not drawn to the same pixel by both ways)."""
        import numpy as np
        A = np.frombuffer(a.constBits(), np.uint8).reshape(a.height(), a.width(), 4).astype(int)
        B = np.frombuffer(b.constBits(), np.uint8).reshape(b.height(), b.width(), 4).astype(int)
        return int((np.abs(A - B).max(axis=2) > 90).sum())

    def test_the_kept_picture_is_what_drawing_afresh_gives(self):
        ed, history, eff, ids, show = self.make()
        for zoom in (1.0, 0.5):
            ed.view.resetTransform()
            ed.view.scale(zoom, zoom)
            kept, fresh = self.shot(ed, True), self.shot(ed, False)
            self.assertLess(self.differ(kept, fresh), kept.width() * kept.height() * 0.004, zoom)
        self.assertTrue(all(it._kept is not None for it in ed.view.items_by_id.values() if hasattr(it, "_kept")
                            and ed.view.viewport().rect().intersects(ed.view.mapFromScene(it.sceneBoundingRect()).boundingRect())))

    def test_a_value_changed_is_seen_at_once(self):
        from kiasecut import edit
        ed, history, eff, ids, show = self.make()
        ed.view.fit()
        before = self.shot(ed, True)
        key = ng.param_key(ids["exposure"], "exposure")
        history.do("調整", edit.set_param, "pic", "fx:" + eff()["id"], key, 3.25, 0)
        show()
        after = self.shot(ed, True)
        self.assertGreater(self.differ(before, after), 0)
        self.assertLess(self.differ(after, self.shot(ed, False)), after.width() * after.height() * 0.004)

    def test_selecting_and_an_error_draw_it_again(self):
        ed, history, eff, ids, show = self.make()
        ed.view.fit()
        it = ed.view.items_by_id[ids["exposure"]]
        plain = self.shot(ed, True)
        it.setSelected(True)
        chosen = self.shot(ed, True)
        self.assertGreater(self.differ(plain, chosen), 0)
        it.setSelected(False)
        it.set_error("壞了")
        self.assertGreater(self.differ(plain, self.shot(ed, True)), 0)
        it.set_error(None)
        self.assertEqual(self.differ(plain, self.shot(ed, True)), 0)

    def test_nodes_only_moved_are_put_there_without_building_the_graph_again(self):
        from kiasecut import edit
        ed, history, eff, ids, show = self.make()
        items = dict(ed.view.items_by_id)
        history.do("移動節點", edit.move_graph_nodes, "pic", eff()["id"], {ids["exposure"]: (640.0, -120.0)})
        show()
        self.assertEqual({k: id(v) for k, v in ed.view.items_by_id.items()}, {k: id(v) for k, v in items.items()})
        it = ed.view.items_by_id[ids["exposure"]]
        self.assertEqual((it.pos().x(), it.pos().y()), (640.0, -120.0))
        self.assertIs(it.node, eff()["graph"]["nodes"][ids["exposure"]])
        history.undo()
        show()
        self.assertIs(ed.view.items_by_id[ids["exposure"]], it)
        self.assertNotEqual((it.pos().x(), it.pos().y()), (640.0, -120.0))
        other = ed.view.items_by_id[ids["curve"]]
        history.do("停用節點", edit.mute_graph_node, "pic", eff()["id"], ids["exposure"], True)     # (the node itself changed: its box is built again, the others stay)
        show()
        self.assertIsNot(ed.view.items_by_id[ids["exposure"]], it)
        self.assertIs(ed.view.items_by_id[ids["curve"]], other)
        self.assertIs(other.scene(), ed.view.scene())
        self.assertIsNone(it.scene())

    def test_a_link_made_builds_only_the_box_it_goes_into_and_the_sockets_follow(self):
        from kiasecut import edit
        ed, history, eff, ids, show = self.make()
        ed.view.fit()
        self.shot(ed, True)
        boxes = dict(ed.view.items_by_id)
        kept = boxes[ids["curve"]]._kept
        src = next(nid for nid, n in eff()["graph"]["nodes"].items() if n["type"] == ng.INPUT)
        history.do("連線", edit.connect_graph, "pic", eff()["id"], src, ids["exposure"], "src")
        show()
        now = ed.view.items_by_id
        self.assertIsNot(now[ids["exposure"]], boxes[ids["exposure"]])          # (its input is linked now)
        self.assertIs(now[ids["curve"]], boxes[ids["curve"]])
        self.assertEqual(len(ed.view.link_items), len(eff()["graph"]["links"]))
        self.assertEqual(len([i for i in ed.view.scene().items() if i.parentItem() is None]),
                         len(now) + len(ed.view.link_items))                     # (nothing of the graph before is left on the scene)
        after = self.shot(ed, True)
        self.assertIs(boxes[ids["curve"]]._kept, kept)                           # (and its picture was not drawn again)
        self.assertLess(self.differ(after, self.shot(ed, False)), after.width() * after.height() * 0.004)
        history.undo()
        show()
        self.assertLess(self.differ(self.shot(ed, True), self.shot(ed, False)), after.width() * after.height() * 0.004)

    def test_far_out_the_nodes_still_show_their_rows(self):
        from kiasecut.ui.node_style import FAR
        self.assertLessEqual(FAR, 0.15)


if __name__ == "__main__":
    unittest.main()
