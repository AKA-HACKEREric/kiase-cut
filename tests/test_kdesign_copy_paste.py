"""KiaseDesign 複製 / 貼上 (design/kdesign-copy-paste-plan.md, 第一段): artboards copied and pasted (one, several; the same
page, another page, another tab), a page copied, where a paste puts layers (Lunacy's Ctrl+V; 貼在滑鼠位置) and into what
(Figma's: a group, above a layer, an artboard), 再製 that remembers how far the copy was moved, 複製樣式 / 貼上樣式, and an
instance pasted into another document taking its component along."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, fx, project  # noqa: E402
from kiasedesign import clipboard, document, shots  # noqa: E402
from kiasedesign.window import DesignWindow, Document  # noqa: E402


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if c.get("name") == name)


def box(level, cid):
    """(left, top, right, bottom) of layer cid of level (one of its own), px."""
    return tuple(round(v, 2) for v in document.extents(document.boxes(level, 0, only={cid})))


def stored(root, kid):
    return json.dumps(edit._stored(root["compounds"][kid]), sort_keys=True, ensure_ascii=False)


class Base(unittest.TestCase):
    def window(self, *args):
        w = DesignWindow(*args)
        w.warn = lambda text, detail="": None
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        return w

    def demo(self):
        w = self.window(*document.demo())
        return w, w.session

    def other_tab(self, w, root=None, kid=None):
        """Another document in a tab of its own, in front."""
        if root is None:
            return w.new_document()
        return w._show_new(Document(root, kid, "other"))

    def pick(self, s, *names):
        ids = [named(s.level(), n)["id"] for n in names]
        s.select(set(ids), ids[0])
        return ids


class ArtboardTests(Base):
    def rects(self, s):
        return {k: document.rect_of(s.root, k) for k in s.boards()}

    def assert_apart(self, s):
        r = list(self.rects(s).values())
        for i, a in enumerate(r):
            for b in r[i + 1:]:
                self.assertFalse(a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3], (a, b))

    def test_one_artboard_copied_and_pasted_on_its_page(self):
        w, s = self.demo()
        a = s.kid
        s.root["compounds"][a].update(design_fill="#123456", design_clip=False)
        n = len(s.history.undo_stack)
        s.select_artboard()
        w.copy_layers()
        self.assertEqual(len(s.history.undo_stack), n)                 # (a copy is no edit)
        made = w.paste_layers()
        self.assertEqual(len(made), 1)
        self.assertEqual(len(s.history.undo_stack), n + 1)
        new = made[0]
        self.assertEqual(s.picked_boards(), [new])
        src, dst = s.root["compounds"][a], s.root["compounds"][new]
        self.assertEqual((dst["width"], dst["height"]), (src["width"], src["height"]))
        self.assertEqual((dst["design_fill"], dst["design_clip"]), ("#123456", False))
        self.assertEqual([c["name"] for c in edit.layers(dst)], [c["name"] for c in edit.layers(src)])
        self.assertFalse({c["id"] for c in project.walk_clips(dst["tracks"])} & {c["id"] for c in project.walk_clips(src["tracks"])})
        x, y, _w, _h = document.rect_of(s.root, new)
        self.assertEqual((x, y), (src["width"] + document.ARTBOARD_GAP, 0))       # (as 再製畫板: right of them all)
        self.assert_apart(s)
        w.paste_layers()                                               # (again: right of that one)
        self.assert_apart(s)
        self.assertEqual(len(s.boards()), 3)
        s.undo()
        s.undo()
        self.assertEqual(s.boards(), [a])

    def test_several_artboards_keep_their_places_to_each_other(self):
        w, s = self.demo()
        a = s.kid
        b = s.add_artboard((300, 200), (1500, 400))
        s.pick_boards([a, b], a)
        w.copy_layers()
        made = w.paste_layers()
        self.assertEqual(len(made), 2)
        self.assertEqual(set(s.picked_boards()), set(made))
        r = self.rects(s)
        self.assertEqual((r[made[1]][0] - r[made[0]][0], r[made[1]][1] - r[made[0]][1]), (1500, 400))
        self.assertEqual(r[made[0]][0], 1800 + document.ARTBOARD_GAP)
        self.assertEqual(r[made[0]][1], 0)
        self.assert_apart(s)
        s.undo()                                                       # (one step)
        self.assertEqual(set(s.boards()), {a, b})

    def test_pasted_on_another_page_and_in_another_tab(self):
        w, s = self.demo()
        a = s.kid
        s.select_artboard()
        w.copy_layers()
        s.add_page()
        first = s.kid
        self.assertTrue(s.on_pasteboard())                             # (a new page has no artboard)
        b = s.add_artboard((300, 200))
        first = b
        made = w.paste_layers()
        self.assertEqual(document.page_of(s.root, made[0]), s.page)
        self.assertEqual(len(s.boards()), 2)
        self.assertEqual(s.root["compounds"][made[0]]["name"], s.root["compounds"][a]["name"] + " 複本")     # (that page has a 畫板 1)
        x, y, _w, _h = document.rect_of(s.root, made[0])
        fx_, fy, fw, _fh = document.rect_of(s.root, first)
        self.assertEqual((x, y), (fx_ + fw + document.ARTBOARD_GAP, fy))          # (right of that page's content)
        doc = self.other_tab(w)
        s2 = doc.session
        s2.add_artboard((300, 200))                                   # (a new document has none of its own)
        made = w.paste_layers()
        self.assertEqual(len(s2.boards()), 2)
        lvl = s2.root["compounds"][made[0]]
        self.assertEqual(sorted(c["name"] for c in edit.layers(lvl)), sorted(c["name"] for c in edit.layers(s.root["compounds"][a])))
        self.assertEqual(len(named(lvl, "Group")["tracks"]), 2)        # (a group's content came with it)
        self.assert_apart(s2)
        pic = document.picture(s2.root, made[0], 200)
        self.assertEqual(pic.convertToFormat(pic.Format.Format_ARGB32), document.picture(s.root, a, 200).convertToFormat(pic.Format.Format_ARGB32))

    def test_cut_leaves_the_page_an_artboard(self):
        w, s = self.demo()
        a = s.kid
        b = s.add_artboard((300, 200))
        s.pick_boards([a, b], a)
        w.copy_layers(cut=True)
        self.assertEqual(len(s.boards()), 0)                           # (as 刪除: all of them go, the pasteboard stays)
        self.assertEqual(len(w.clipboard["boards"]), 2)
        made = w.paste_layers()                                        # (back on the page that has none now)
        self.assertEqual(len(made), 2)
        self.assertEqual(len(s.boards()), 2)

    def test_a_page_is_copied_whole(self):
        w, s = self.demo()
        a = s.kid
        s.add_artboard((300, 200), (1500, 50))
        s.set_level(a)
        w.add_text((-200, 100))                                        # (outside the artboards: on the pasteboard)
        pg = s.page
        pb = pg["pasteboard"]
        self.assertTrue(edit.layers(s.root["compounds"][pb]))
        before = {k: stored(s.root, k) for k in document.levels(s.root, pg)}
        ids = {c["id"] for k in document.levels(s.root, pg) for c in project.walk_clips(s.root["compounds"][k]["tracks"])}
        n = len(s.history.undo_stack)
        w.layers_page.dup_page.click()
        self.assertEqual(len(s.history.undo_stack), n + 1)
        new = s.page
        self.assertIsNot(new, pg)
        pgs = [g for g in document.pages(s.root) if not g.get("component")]
        self.assertEqual(pgs.index(new), pgs.index(pg) + 1)
        self.assertEqual(new["name"], pg["name"] + " 複本")
        self.assertEqual([(x["x"], x["y"]) for x in new["artboards"]], [(x["x"], x["y"]) for x in pg["artboards"]])
        comps = s.root["compounds"]
        self.assertEqual([comps[x["kid"]]["name"] for x in new["artboards"]], [comps[x["kid"]]["name"] for x in pg["artboards"]])
        self.assertFalse({x["kid"] for x in new["artboards"]} & {x["kid"] for x in pg["artboards"]})
        self.assertNotEqual(new["pasteboard"], pb)
        mine = {c["id"] for k in document.levels(s.root, new) for c in project.walk_clips(comps[k]["tracks"])}
        self.assertEqual(len(mine), len(ids))
        self.assertFalse(mine & ids)                                   # (every layer an id of its own)
        self.assertEqual({k: stored(s.root, k) for k in document.levels(s.root, pg)}, before)      # (the page copied: as it was)
        self.assertEqual(box(comps[new["pasteboard"]], edit.layers(comps[new["pasteboard"]])[0]["id"]),
                         box(comps[pb], edit.layers(comps[pb])[0]["id"]))
        s.undo()
        self.assertIs(s.page, next(g for g in document.pages(s.root) if g["id"] == pg["id"]))
        self.assertEqual(len([g for g in document.pages(s.root) if not g.get("component")]), 1)


class PlaceTests(Base):
    def test_in_its_own_artboard_where_it_was(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        was = box(s.level(), rid)
        doc_was = s.history.snap()
        w.copy_layers()
        self.assertEqual(s.history.snap(), doc_was)                    # (a copy changes nothing)
        (c,) = w.paste_layers()
        self.assertEqual(box(s.level(), c["id"]), was)
        self.assertEqual(s.selected_ids, {c["id"]})
        s.undo()
        self.assertEqual(s.history.snap(), doc_was)

    def test_in_another_artboard_from_its_corner_or_in_its_middle(self):
        w, s = self.demo()
        a = s.kid
        (rid,) = self.pick(s, "Rectangle")
        l, t, r, b = box(s.level(), rid)
        w.copy_layers()
        big = s.add_artboard((2000, 1500))
        (c,) = w.paste_layers()
        self.assertEqual(s.kid, big)
        self.assertEqual(box(s.level(), c["id"]), (l, t, r, b))        # (the same from the top left corner, as big)
        small = s.add_artboard((320, 200))
        (c,) = w.paste_layers()
        self.assertEqual(s.kid, small)
        bl, bt, br, bb = box(s.level(), c["id"])
        self.assertEqual((br - bl, bb - bt), (r - l, b - t))
        self.assertAlmostEqual((bl + br) / 2, 160, delta=1)            # (it does not fit there: in the middle)
        self.assertAlmostEqual((bt + bb) / 2, 100, delta=1)
        s.set_level(a)
        self.assertEqual(len(edit.layers(s.level())), 6)

    def test_on_the_pasteboard_where_it_was_on_the_page(self):
        w, s = self.demo()
        a = s.kid
        s.move_artboard(a, 300, 200)
        (rid,) = self.pick(s, "Rectangle")
        l, t, r, b = box(s.level(), rid)
        w.copy_layers()
        w.add_text((-900, -900))
        pb = s.page["pasteboard"]
        self.assertEqual(s.kid, pb)
        s.select(())
        (c,) = w.paste_layers()
        self.assertEqual(s.kid, pb)
        self.assertEqual(box(s.level(), c["id"]), (l + 300, t + 200, r + 300, b + 200))
        w.copy_layers()                                                # (and back from the pasteboard into the artboard)
        s.set_level(a)
        (c,) = w.paste_layers()
        self.assertEqual(box(s.level(), c["id"]), (l, t, r, b))

    def test_at_the_mouse(self):
        w, s = self.demo()
        a = s.kid
        b = s.add_artboard((600, 600), (2000, 0))
        s.set_level(a)
        ids = self.pick(s, "Rectangle", "Ellipse")
        ext = document.extents([x for x in document.boxes(s.level(), 0, only=set(ids))])
        size = (ext[2] - ext[0], ext[3] - ext[1])
        w.copy_layers()
        made = w.paste_layers(at=(2300, 250))                          # (over the other artboard)
        self.assertEqual(s.kid, b)
        got = document.extents(document.boxes(s.level(), 0, only={c["id"] for c in made}))
        self.assertAlmostEqual((got[0] + got[2]) / 2, 300, delta=1)    # (their middle at the point)
        self.assertAlmostEqual((got[1] + got[3]) / 2, 250, delta=1)
        self.assertAlmostEqual(got[2] - got[0], size[0], delta=0.01)
        self.assertAlmostEqual(got[3] - got[1], size[1], delta=0.01)
        self.assertEqual([c["id"] for c in edit.layers(s.level())][:2], [c["id"] for c in made])     # (on top)
        made = w.paste_layers(at=(-500, -400))                         # (outside every artboard: the pasteboard)
        self.assertTrue(s.on_pasteboard())
        got = document.extents(document.boxes(s.level(), 0, only={c["id"] for c in made}))
        self.assertAlmostEqual((got[0] + got[2]) / 2, -500, delta=1)
        self.assertAlmostEqual((got[1] + got[3]) / 2, -400, delta=1)
        s.set_level(a)
        self.pick(s, "Group")
        w.mouse_page = lambda: None                                    # (the mouse off the canvas: as Ctrl+V)
        made = w.paste_layers(here=True)
        self.assertEqual(s.kid, a)
        self.assertEqual(edit.layer_parent(s.level(), made[0]["id"]), named(s.level(), "Group")["id"])

    def test_a_layer_inside_a_moved_group_is_copied_where_it_is_seen(self):
        w, s = self.demo()
        lvl = s.level()
        g = named(lvl, "Group")
        s.apply("移動位置", lambda level: edit.set_param(level, g["id"], "transform", "x", -0.4, 0))
        lvl = s.level()
        star = named(lvl, "Star")
        seen = next(b for gb in document.boxes(lvl) if gb.clip["id"] == g["id"] for b in gb.kids if b.clip["id"] == star["id"])
        dx = -0.4 * lvl["width"] / 2                                   # (a group's layers are measured in the group: it was at 0)
        want = [v + (dx if i % 2 == 0 else 0) for i, v in enumerate(document.extents([seen]))]
        s.select({star["id"]}, star["id"])
        was = s.history.snap()
        w.copy_layers()
        self.assertEqual(s.history.snap(), was)
        s.select(())
        (c,) = w.paste_layers()
        self.assertIsNone(edit.layer_parent(s.level(), c["id"]))
        got = box(s.level(), c["id"])
        for a, b in zip(got, want):
            self.assertAlmostEqual(a, b, delta=0.6)


class TargetTests(Base):
    def test_nothing_picked_on_top_of_the_open_level(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        w.copy_layers()
        s.select(())
        (c,) = w.paste_layers()
        self.assertEqual(edit.layers(s.level())[0]["id"], c["id"])

    def test_a_layer_picked_right_above_it(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        w.copy_layers()
        (eid,) = self.pick(s, "Ellipse")
        (c,) = w.paste_layers()
        order = [x["id"] for x in edit.layers(s.level())]
        self.assertEqual(order.index(c["id"]), order.index(eid) - 1)
        (sid,) = self.pick(s, "Star")                                  # (a layer in a group: above it, in that group)
        (c,) = w.paste_layers()
        g = named(s.level(), "Group")
        self.assertEqual(edit.layer_parent(s.level(), c["id"]), g["id"])
        order = [x["id"] for x in edit.layers(g)]
        self.assertEqual(order.index(c["id"]), order.index(sid) - 1)
        self.assertEqual(box(s.level(), rid)[2] - box(s.level(), rid)[0], 300)

    def test_a_group_picked_into_it_but_not_a_boolean_one(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        was = box(s.level(), rid)
        w.copy_layers()
        (gid,) = self.pick(s, "Group")
        (c,) = w.paste_layers()
        g = named(s.level(), "Group")
        self.assertEqual(edit.layer_parent(s.level(), c["id"]), gid)
        self.assertEqual(edit.layers(g)[0]["id"], c["id"])             # (on top in it)
        seen = next(b for gb in document.boxes(s.level()) if gb.clip["id"] == gid for b in gb.kids if b.clip["id"] == c["id"])
        for a, b in zip(document.extents([seen]), was):
            self.assertAlmostEqual(a, b, delta=0.6)                    # (where it was on the artboard)
        (bid,) = self.pick(s, "Boolean")
        (c,) = w.paste_layers()
        self.assertIsNone(edit.layer_parent(s.level(), c["id"]))
        order = [x["id"] for x in edit.layers(s.level())]
        self.assertEqual(order.index(c["id"]), order.index(bid) - 1)

    def test_an_artboard_picked_on_top_of_it(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        w.copy_layers()
        b = s.add_artboard((1280, 840))
        s.select_artboard(b)
        (c,) = w.paste_layers()
        self.assertEqual(s.kid, b)
        self.assertEqual([x["id"] for x in edit.layers(s.level())], [c["id"]])

    def test_into_an_auto_layout_it_is_laid_out(self):
        w, s = self.demo()
        ids = self.pick(s, "Rectangle", "Ellipse")
        w.add_layout()
        g = s.selected_clips()[0]
        self.assertTrue(project.is_group(g))
        (tid,) = self.pick(s, "Title")
        w.copy_layers()
        s.select({g["id"]}, g["id"])
        (c,) = w.paste_layers()
        g = edit.find(s.level(), g["id"])[1]
        self.assertEqual(edit.layer_parent(s.level(), c["id"]), g["id"])
        gb = next(b for b in document.boxes(s.level()) if b.clip["id"] == g["id"])
        rows = sorted((document.extents([k]) for k in gb.kids), key=lambda e: e[0])
        self.assertEqual(len(rows), 3)
        for a, b in zip(rows, rows[1:]):
            self.assertAlmostEqual(b[0] - a[2], 10, delta=0.6)         # (in the row, its gap between them)
        self.assertTrue(ids)


class DuplicateTests(Base):
    def move(self, s, cid, dx, dy):
        lvl = s.level()
        W, H = lvl["width"], lvl["height"]
        tf = edit.find(lvl, cid)[1]["transform"]
        s.apply("移動位置", lambda level: [edit.set_param(level, cid, "transform", "x", tf["x"] + dx / (W / 2), 0),
                                         edit.set_param(level, cid, "transform", "y", tf["y"] - dy / (H / 2), 0)])

    def test_again_puts_the_next_one_as_far_again(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        l, t, r, b = box(s.level(), rid)
        w.layer_action("copy")
        (c1,) = s.selected_ids
        self.assertEqual(box(s.level(), c1), (l, t, r, b))             # (in place, as ever)
        self.move(s, c1, 40, 25)
        got = []
        for _ in range(3):
            w.layer_action("copy")
            (c,) = s.selected_ids
            got.append(box(s.level(), c))
        self.assertEqual([(g[0] - l, g[1] - t) for g in got], [(80, 50), (120, 75), (160, 100)])
        n = len(s.history.undo_stack)
        s.undo()
        self.assertEqual(len(s.history.undo_stack), n - 1)             # (each one step)

    def test_another_selection_or_another_edit_forgets_it(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        l, t, _r, _b = box(s.level(), rid)
        w.layer_action("copy")
        (c1,) = s.selected_ids
        self.move(s, c1, 40, 0)
        s.select({rid}, rid)                                           # (another selection)
        w.layer_action("copy")
        (c,) = s.selected_ids
        self.assertEqual(box(s.level(), c)[:2], (l, t))
        self.move(s, c, 40, 0)
        s.apply("調整", lambda level: edit.set_param(level, c, "transform", "opacity", 0.5, 0))     # (another edit)
        w.layer_action("copy")
        (c2,) = s.selected_ids
        self.assertEqual(box(s.level(), c2)[:2], (l + 40, t))          # (in place: on its original)

    def test_artboards_too(self):
        w, s = self.demo()
        a = s.kid
        s.select_artboard()
        w.layer_action("copy")
        b = s.kid
        self.assertNotEqual(a, b)
        x, y = s.origin()
        self.assertEqual((x, y), (1280 + document.ARTBOARD_GAP, 0))
        s.move_artboard(b, 0, 1000)
        w.layer_action("copy")
        self.assertEqual(s.origin(), (0, 2000))
        w.layer_action("copy")
        self.assertEqual(s.origin(), (0, 3000))
        self.assertEqual(len(s.boards()), 4)
        s.select_artboard(a)
        w.layer_action("copy")                                         # (another one picked: where it covers no other)
        self.assertEqual(s.origin(), (1280 + document.ARTBOARD_GAP, 0))


class StyleTests(Base):
    def test_shape_to_shape(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")

        def dress(lvl):
            for k, v in (("stroke_on", True), ("stroke_color", "#ff0000"), ("stroke", 6), ("stroke_align", "outside"),
                         ("stroke_dash", "dash"), ("radius", 18), ("fill_type", "gradient"), ("fill_color2", "#00ff00")):
                edit.set_param(lvl, rid, "asset", k, v, 0)
            edit.set_param(lvl, rid, "transform", "opacity", 0.4, 0)
            edit.set_param(lvl, rid, "clip", "blend", "multiply", 0)
            edit.add_effect(lvl, rid, "builtin:blur")
            edit.add_effect(lvl, rid, fx.GRAPH)
            edit.set_backdrop(lvl, rid, True, False)
        s.apply("x", dress)
        src = edit.find(s.level(), rid)[1]
        w.copy_style()
        ids = self.pick(s, "Square", "Ellipse")
        before = {i: box(s.level(), i) if not edit.layer_parent(s.level(), i) else None for i in ids}
        shape = {i: {k: edit.find(s.level(), i)[1]["asset"].get(k) for k in ("family", "w", "h")} for i in ids}
        n = len(s.history.undo_stack)
        w.paste_style()
        self.assertEqual(len(s.history.undo_stack), n + 1)             # (every layer picked, one step)
        for i in ids:
            c = edit.find(s.level(), i)[1]
            a = c["asset"]
            for k in ("color", "stroke_on", "stroke_color", "stroke", "stroke_align", "stroke_dash", "fill_type", "fill_color2"):
                self.assertEqual(a.get(k), src["asset"].get(k), k)
            self.assertEqual(c["transform"]["opacity"], 0.4)
            self.assertEqual(c.get("blend"), "multiply")
            self.assertEqual([e["filter"] for e in c["effects"]], [e["filter"] for e in src["effects"]])
            self.assertFalse({e["id"] for e in c["effects"]} & {e["id"] for e in src["effects"]})
            self.assertEqual(c.get("backdrop"), {"on": True, "hide": False})
            self.assertEqual({k: a.get(k) for k in ("family", "w", "h")}, shape[i])       # (not the shape, not the size)
            if before[i]:
                self.assertEqual(box(s.level(), i), before[i])         # (nor the place)
        self.assertEqual(named(s.level(), "Square")["asset"].get("radius"), 18)
        self.assertNotIn("radius", named(s.level(), "Ellipse")["asset"])                 # (an ellipse has no corners)
        s.undo()
        self.assertFalse(named(s.level(), "Ellipse").get("effects"))

    def test_shape_to_text_and_back(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        w.copy_style()
        (tid,) = self.pick(s, "Title")
        t0 = json.loads(json.dumps(edit.find(s.level(), tid)[1]["text"]))
        w.paste_style()
        t1 = edit.find(s.level(), tid)[1]["text"]
        self.assertEqual([round(v, 2) for v in t1["color"]], [round(int("3d7bd9"[i:i + 2], 16) / 255, 2) for i in (0, 2, 4)])
        for k in ("content", "size", "font_path", "letter_spacing"):
            self.assertEqual(t1.get(k), t0.get(k), k)                  # (a shape has no type settings: left alone)
        s.apply("x", lambda lvl: edit.set_param(lvl, tid, "text", "color", [1.0, 0.5, 0.0], 0))
        w.copy_style()
        self.pick(s, "Ellipse")
        was = dict(named(s.level(), "Ellipse")["asset"])
        w.paste_style()
        a = named(s.level(), "Ellipse")["asset"]
        self.assertEqual([round(v, 2) for v in a["color"][:3]], [1.0, 0.5, 0.0])
        self.assertEqual((a["w"], a["h"], a.get("stroke")), (was["w"], was["h"], was.get("stroke")))

    def test_text_to_text(self):
        w, s = self.demo()
        (tid,) = self.pick(s, "Title")
        w.add_text((300, 300))
        (other,) = s.selected_ids

        def dress(lvl):
            for k, v in (("size", 4.0), ("letter_spacing", 0.2), ("line_spacing", 0.3), ("align", "left"),
                         ("ot_features", ["tnum"]), ("color", [0.2, 0.4, 0.6]), ("stroke_on", True), ("stroke", 3.0)):
                edit.set_param(lvl, tid, "text", k, v, 0)
        s.apply("x", dress)
        s.select({tid}, tid)
        w.copy_style()
        s.select({other}, other)
        place = box(s.level(), other)[:2]
        w.paste_style()
        a, b = edit.find(s.level(), tid)[1]["text"], edit.find(s.level(), other)[1]["text"]
        for k in ("size", "letter_spacing", "line_spacing", "align", "ot_features", "color", "stroke_on", "stroke", "font_path"):
            self.assertEqual(b.get(k), a.get(k), k)
        self.assertEqual(b["content"], "Text")                         # (not the words)
        self.assertNotEqual(a["content"], b["content"])
        self.assertTrue(place)


class ComponentTests(Base):
    def component(self, w, s, *names):
        self.pick(s, *names)
        kid = w.create_component()
        (inst,) = s.selected_ids
        return kid, inst

    def test_an_instance_takes_its_component_to_another_document(self):
        w, s = self.demo()
        kid, inst = self.component(w, s, "Rectangle", "Ellipse")
        s.select({inst}, inst)
        look = box(s.level(), inst)
        w.copy_layers()
        doc = self.other_tab(w)
        s2 = doc.session
        self.assertEqual(document.components(s2.root), [])
        (c,) = w.paste_layers()
        (new,) = document.components(s2.root)
        self.assertEqual(c["compound_id"], new)
        self.assertTrue(document.is_component_page(document.component_page(s2.root, new)))
        self.assertEqual(s2.root["compounds"][new]["name"], s.root["compounds"][kid]["name"])
        self.assertEqual(stored(s2.root, new), stored(s.root, kid))    # (the component as it is: its layers' ids too)
        self.assertEqual(box(s2.level(), c["id"]), look)
        self.assertEqual(len(document.pages(s2.root)), 2)
        (c2,) = w.paste_layers()                                       # (again: the document has it now)
        self.assertEqual(document.components(s2.root), [new])
        self.assertEqual(c2["compound_id"], new)
        # the other document's own component is never written over
        s2.root_edit("x", lambda root: root["compounds"][new].update(name="mine") or
                     edit.layers(root["compounds"][new])[0]["transform"].update(opacity=0.3) or True)
        mine = stored(s2.root, new)
        s2.select(())
        (c3,) = w.paste_layers()
        self.assertEqual(c3["compound_id"], new)
        self.assertEqual(document.components(s2.root), [new])
        self.assertEqual(stored(s2.root, new), mine)
        s2.undo()
        s2.undo()
        s2.undo()
        s2.undo()
        self.assertEqual(document.components(s2.root), [])             # (bringing it is part of the paste's step)

    def test_a_variant_takes_its_set(self):
        w, s = self.demo()
        kid, inst = self.component(w, s, "Rectangle")
        other = s.root_edit("v", lambda root: document.add_variant(root, kid))
        sid = document.set_of(s.root, kid)
        self.assertEqual(len(document.variants(s.root, sid)), 2)
        s.select({inst}, inst)
        w.copy_layers()
        doc = self.other_tab(w)
        s2 = doc.session
        (c,) = w.paste_layers()
        self.assertIn(sid, s2.root["component_sets"])
        vs = document.variants(s2.root, sid)
        self.assertEqual(len(vs), 2)
        self.assertIn(c["compound_id"], vs)
        self.assertEqual(sorted(document.variant_name(s2.root, k) for k in vs), sorted(document.variant_name(s.root, k) for k in (kid, other)))
        self.assertEqual(s2.root["component_sets"][sid]["name"], s.root["component_sets"][sid]["name"])
        w.paste_layers()
        self.assertEqual(len(document.variants(s2.root, sid)), 2)

    def test_in_a_pasted_artboard_and_in_a_group(self):
        w, s = self.demo()
        kid, inst = self.component(w, s, "Rectangle")
        s.select({inst, named(s.level(), "Ellipse")["id"]}, inst)
        w.layer_action("group")
        s.select_artboard()
        w.copy_layers()
        doc = self.other_tab(w)
        s2 = doc.session
        (b,) = w.paste_layers()
        (new,) = document.components(s2.root)
        shown = [c for c in project.walk_clips(s2.root["compounds"][b]["tracks"]) if c.get("type") == "compound" and not project.is_group(c)]
        self.assertEqual([c["compound_id"] for c in shown], [new])
        self.assertEqual(len({c["id"] for _k, c in document.instances(s2.root, new)}), 1)
        used = {c.get("compound_id") for comp in s2.root["compounds"].values() for c in project.walk_clips(comp["tracks"])}
        mine = {x["kid"] for g in document.pages(s2.root) for x in g["artboards"]} | \
            {g.get("pasteboard") for g in document.pages(s2.root)}
        self.assertFalse([k for k, v in s2.root["compounds"].items() if k not in used | mine and not v.get("fit")])   # (nothing left behind)

    def test_in_its_own_document_it_is_shared_as_ever(self):
        w, s = self.demo()
        kid, inst = self.component(w, s, "Rectangle")
        n = len(document.pages(s.root))
        s.select({inst}, inst)
        w.copy_layers()
        (c,) = w.paste_layers()
        self.assertEqual(c["compound_id"], kid)
        self.assertEqual(len(document.pages(s.root)), n)
        self.assertEqual(len(document.instances(s.root, kid)), 2)
        ok = w.paste_layers  # (inside the component itself: refused, nothing changed)
        s.edit_component(kid)
        was = s.history.snap()
        self.assertFalse(ok())
        self.assertEqual(s.history.snap(), was)


class KeyTests(Base):
    def test_the_commands_and_the_menu(self):
        from kiasecut import shortcuts
        w, s = self.demo()
        for cid, key in (("design.paste_here", "Ctrl+Shift+V"), ("design.copy_style", "Ctrl+Alt+C"), ("design.paste_style", "Ctrl+Alt+V")):
            self.assertIn(cid, shortcuts.BY_ID)
            self.assertIn(key, [str(k) for k in shortcuts.keys(cid)])
        texts = [a.text() for a in w.findChildren(type(w.topbar.pixel_grid))]
        for t in ("貼在滑鼠位置", "複製樣式", "貼上樣式", "複製頁面"):
            self.assertIn(t, texts)


if __name__ == "__main__":
    unittest.main()
