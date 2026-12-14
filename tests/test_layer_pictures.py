"""kiasecut/ui/layerpictures.py: a level drawn as its layers' pictures laid on each other gives the picture the renderer
gives of the whole level, draws only the layers that changed, and can be given a budget; with it, what made a canvas of
thousands of layers slow besides drawing: the equal-gap snapping (canvasgeo.gap_snaps) and the Preview measuring every
layer for every paint (Preview.boxes_stamp)."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import canvasgeo, edit, gpu, render  # noqa: E402
from kiasecut.ui import layerpictures  # noqa: E402
from kiasecut.ui.layerpictures import Layered  # noqa: E402
from kiasecut.ui.preview import Preview  # noqa: E402
from kiasedesign import document  # noqa: E402

W, H = 640, 420


def pixels(img):
    return render.image_to_array(img).astype(int)


def shapes(n=24, seed=1):
    """(root, artboard) of a document with n shapes and two texts on one artboard."""
    rnd = random.Random(seed)
    root, kid = document.new()
    lvl = root["compounds"][kid]
    edit.ROOTS.append(root)
    try:
        document._shape(root, lvl, "shape.rect", "#f4f1ea", "#000000", "Background", 0, 0, *document.ARTBOARD)
        for j in range(n):
            key = ("shape.rect", "shape.circle", "shape.star", "shape.roundrect")[j % 4]
            document._shape(root, lvl, key, "#%06x" % rnd.randrange(0x1000000), "#000000", f"Shape {j}", rnd.uniform(-0.9, 0.9),
                            rnd.uniform(-0.9, 0.9), rnd.uniform(60, 300), rnd.uniform(40, 200))
        for j in range(2):
            t = edit.add_text(lvl, 0, f"Text {j}", style={"size": 6.0, "color": [0.1, 0.1, 0.12]})
            edit.set_param(lvl, t["id"], "transform", "y", -0.3 - 0.3 * j)
        edit.flatten_static(lvl, root["fps"])
    finally:
        edit.ROOTS.pop()
    return root, kid


class Base(unittest.TestCase):
    def setUp(self):
        self.was = gpu.enabled
        gpu.enabled = False
        self.addCleanup(setattr, gpu, "enabled", self.was)
        self.whole = render.Renderer()
        self.layered = Layered(render.Renderer())

    def same(self, a, b, levels=0, most=0):
        """Pictures a and b are the same: no colour more than `levels` apart, and at most `most` px differing at all."""
        self.assertIsNotNone(b)
        A, B = pixels(a), pixels(b)
        self.assertEqual(A.shape, B.shape)
        d = np.abs(A - B)
        self.assertLessEqual(int(d.max()), levels)
        self.assertLessEqual(int((d.max(2) > 0).sum()), most)
        self.assertGreater(int(A[..., 3].sum()), 0)                  # (something was drawn)


class SamePicture(Base):
    def test_the_demo_document_whole_with_a_margin_and_by_part(self):
        root, kid = document.demo()                                  # (shapes, a text, a group with a node effect, a path group)
        view = document.artboard_view(root, kid)
        for kw in ({}, {"margin": 0.25}, {"region": (0.2, 0.1, 0.7, 0.6)}, {"region": (-0.1, -0.1, 0.4, 0.5)}):
            self.same(self.whole.render(view, 0, W, H, alpha=True, **kw), self.layered.render(view, 0, W, H, **kw))
        part = (0.3, 0.3, 0.6, 0.55)
        a = self.whole.render(view, 0, 3 * W, 3 * H, alpha=True, region=part)
        b = self.layered.render(view, 0, 3 * W, 3 * H, region=part)
        self.same(a, b)
        self.assertEqual(b.text("rect"), a.text("rect"))            # (where the part is, as the renderer says it)

    def test_many_shapes(self):
        root, kid = shapes()
        view = document.artboard_view(root, kid)
        self.same(self.whole.render(view, 0, W, H, alpha=True), self.layered.render(view, 0, W, H))
        a = self.whole.render(view, 0, W, H, alpha=True, region=(0.25, 0.2, 0.8, 0.9))
        self.same(a, self.layered.render(view, 0, W, H, region=(0.25, 0.2, 0.8, 0.9)), levels=1, most=a.width() * a.height() // 200)

    def test_an_effect_that_reaches_far_past_its_layer(self):
        root, kid = shapes(3)
        lvl = root["compounds"][kid]
        c = lvl["tracks"][2]["clips"][0]
        made = edit.add_effect(lvl, c["id"], "blur")
        eid = made["id"] if isinstance(made, dict) else c["effects"][-1]["id"]
        fx = next(e for e in c["effects"] if e["id"] == eid)
        for k, v in fx.get("params", {}).items():                    # (as far as it goes: past the room a layer is first given)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                fx["params"][k] = 60.0
        view = document.artboard_view(root, kid)
        a = self.whole.render(view, 0, W, H, alpha=True, margin=0.25)
        self.same(a, self.layered.render(view, 0, W, H, margin=0.25), levels=2, most=a.width() * a.height() // 20)

    def test_levels_whose_layers_do_not_stay_apart_are_left_to_the_renderer(self):
        root, kid = shapes(4)
        lvl = root["compounds"][kid]
        view = document.artboard_view(root, kid)
        self.assertIsNotNone(self.layered.render(view, 0, W, H))
        lvl["tracks"][2]["clips"][0]["blend"] = "multiply"
        self.assertIsNone(self.layered.render(view, 0, W, H))
        lvl["tracks"][2]["clips"][0]["blend"] = "normal"
        lvl["tracks"][1]["solo"] = True
        self.assertIsNone(self.layered.render(view, 0, W, H))
        del lvl["tracks"][1]["solo"]
        self.assertIsNone(self.layered.render(view, 0, W, H, alpha=False))
        self.assertIsNotNone(self.layered.render(view, 0, W, H))


class VectorLayers(Base):
    """A layer that is one vector drawing is learnt when it is first drawn and drawn from that at other sizes
    (layerpictures.Plan): the same picture, without going through the renderer again."""

    def setUp(self):
        super().setUp()
        self.layered.renderer.sharp = self.layered.renderer.square = True    # (as KiaseDesign's canvas draws)
        self.plain = Layered(render.Renderer())                              # ... and one that never learns
        self.plain.renderer.sharp = self.plain.renderer.square = True
        self.plain._learn = lambda *a: False

    def doc(self):
        """(the view, {what was done to it: that shape})."""
        root, kid = shapes(12)
        lvl = root["compounds"][kid]
        by = {t["clips"][0]["name"]: t["clips"][0] for t in lvl["tracks"]}
        made = {"plain": by["Shape 0"], "turned": by["Shape 1"], "faint": by["Shape 2"], "outlined": by["Shape 3"],
                "fade": by["Shape 4"], "effect": by["Shape 5"], "scaled": by["Shape 6"], "text": by["Text 0"]}
        edit.ROOTS.append(root)
        try:
            edit.set_param(lvl, made["turned"]["id"], "transform", "rotation", 33.0)
            edit.set_param(lvl, made["faint"]["id"], "transform", "opacity", 0.4)
            edit.set_param(lvl, made["outlined"]["id"], "asset", "stroke_on", True)
            edit.set_param(lvl, made["outlined"]["id"], "asset", "stroke", 9)
            edit.set_param(lvl, made["fade"]["id"], "asset", "fade", 30)
            edit.add_effect(lvl, made["effect"]["id"], "blur")
            edit.set_param(lvl, made["scaled"]["id"], "transform", "scale", 1.7)
        finally:
            edit.ROOTS.pop()
        return document.artboard_view(root, kid), made

    def test_the_same_picture_at_every_size(self):
        view, clips = self.doc()
        first = self.layered.render(view, 0, W, H)
        self.same(self.plain.render(view, 0, W, H), first, levels=1, most=W * H)
        self.assertEqual(self.layered.replayed, 0)                           # (the first time: through the renderer)
        for w, h, region in ((W * 2, H * 2, None), (W // 3, H // 3, None), (W * 5, H * 5, (0.2, 0.3, 0.5, 0.6)),
                             (round(W * 1.37), round(H * 1.37), None)):
            n = self.layered.replayed
            got = self.layered.render(view, 0, w, h, region=region)
            self.assertGreater(self.layered.replayed, n)
            self.same(self.plain.render(view, 0, w, h, region=region), got, levels=2, most=w * h)

    def test_what_is_learnt_and_what_is_left_to_the_renderer(self):
        view, clips = self.doc()
        self.layered.render(view, 0, W, H)
        plans = {}
        for tr in view["tracks"]:
            key = next(k for k in self.layered._plans if k[0] == layerpictures.digest(tr))
            plans[tr["clips"][0]["id"]] = self.layered._plans[key]
        for what in ("plain", "turned", "faint", "outlined", "scaled"):         # (vectors)
            self.assertIsInstance(plans[clips[what]["id"]], layerpictures.Plan, what)
        for what in ("fade", "effect", "text"):                              # (邊緣淡出, an effect, words: the renderer's)
            self.assertIs(plans[clips[what]["id"]], False, what)
        n, d = self.layered.replayed, self.layered.drawn
        self.layered.render(view, 0, W * 2, H * 2)
        learnt = sum(1 for p in plans.values() if p)
        self.assertEqual(self.layered.replayed - n, learnt)
        self.assertEqual(self.layered.drawn - d, len(view["tracks"]))

    def test_a_layer_changed_is_learnt_again(self):
        view, clips = self.doc()
        self.layered.render(view, 0, W, H)
        n = self.layered.replayed
        root_view = dict(view)
        tr = next(t for t in view["tracks"] if t["clips"][0]["id"] == clips["turned"]["id"])
        tr["clips"][0]["asset"] = dict(tr["clips"][0]["asset"], color="#00ff00")
        got = self.layered.render(root_view, 0, W, H)
        self.assertEqual(self.layered.replayed, n)                           # (its new look: through the renderer once)
        self.same(self.plain.render(root_view, 0, W, H), got, levels=1, most=W * H)
        got = self.layered.render(root_view, 0, W * 2, H * 2)
        self.same(self.plain.render(root_view, 0, W * 2, H * 2), got, levels=2, most=4 * W * H)


class OnlyWhatChanged(Base):
    def setUp(self):
        super().setUp()
        self.root, self.kid = shapes()
        self.lvl = self.root["compounds"][self.kid]
        self.view = lambda: document.artboard_view(self.root, self.kid)

    def test_one_layer_changed_is_one_layer_drawn_and_the_picture_mended(self):
        L = self.layered
        L.render(self.view(), 0, W, H)
        n, m = L.drawn, L.mended
        self.assertEqual(n, len(self.lvl["tracks"]))
        c = self.lvl["tracks"][10]["clips"][0]
        edit.set_param(self.lvl, c["id"], "transform", "x", c["transform"]["x"] + 0.2)
        b = L.render(self.view(), 0, W, H)
        self.assertEqual((L.drawn - n, L.mended - m), (1, 1))
        self.same(self.whole.render(self.view(), 0, W, H, alpha=True), b)
        self.assertFalse(L.same)
        L.render(self.view(), 0, W, H)
        self.assertEqual(L.drawn - n, 1)
        self.assertTrue(L.same)                                      # (nothing changed: the picture it gave)

    def test_a_layer_hidden_shown_removed_and_put_back(self):
        L = self.layered
        L.render(self.view(), 0, W, H)
        tr = self.lvl["tracks"][7]
        tr["hidden"] = True
        self.same(self.whole.render(self.view(), 0, W, H, alpha=True), L.render(self.view(), 0, W, H))
        del tr["hidden"]
        self.same(self.whole.render(self.view(), 0, W, H, alpha=True), L.render(self.view(), 0, W, H))
        self.lvl["tracks"].remove(tr)
        self.same(self.whole.render(self.view(), 0, W, H, alpha=True), L.render(self.view(), 0, W, H))
        self.lvl["tracks"].insert(3, tr)                              # (another place in the stack)
        n = L.drawn
        self.same(self.whole.render(self.view(), 0, W, H, alpha=True), L.render(self.view(), 0, W, H))
        self.assertEqual(L.drawn, n)                                  # (its picture was kept)

    def test_a_pan_at_one_zoom_draws_nothing_again(self):
        L = self.layered
        L.render(self.view(), 0, 2 * W, 2 * H, region=(0.0, 0.0, 0.6, 1.0))
        L.render(self.view(), 0, 2 * W, 2 * H, region=(0.4, 0.0, 1.0, 1.0))
        n = L.drawn
        b = L.render(self.view(), 0, 2 * W, 2 * H, region=(0.2, 0.2, 0.8, 0.8))
        self.assertEqual(L.drawn, n)
        a = self.whole.render(self.view(), 0, 2 * W, 2 * H, alpha=True, region=(0.2, 0.2, 0.8, 0.8))
        self.same(a, b, levels=1, most=a.width() * a.height() // 200)

    def test_what_is_out_of_sight_is_not_drawn(self):
        L = self.layered
        L.render(self.view(), 0, 4 * W, 4 * H, region=(0.45, 0.45, 0.55, 0.55))
        self.assertLess(L.drawn, len(self.lvl["tracks"]))

    def test_a_budget_stops_early_and_the_next_calls_finish(self):
        L = self.layered
        first = L.render(self.view(), 0, W, H, budget=0.0)
        self.assertIsNotNone(first)
        self.assertGreater(L.pending, 0)
        for _ in range(len(self.lvl["tracks"]) + 2):
            b = L.render(self.view(), 0, W, H, budget=0.0)
            if not L.pending:
                break
        self.assertEqual(L.pending, 0)
        self.same(self.whole.render(self.view(), 0, W, H, alpha=True), b)

    def test_a_budget_shows_the_other_size_meanwhile(self):
        L = self.layered
        L.render(self.view(), 0, W, H)
        n = L.drawn
        b = L.render(self.view(), 0, 2 * W, 2 * H, budget=0.0)        # (a zoom: nearly nothing drawn for the new size yet)
        self.assertLess(L.drawn - n, 3)
        a = pixels(self.whole.render(self.view(), 0, 2 * W, 2 * H, alpha=True))
        self.assertLess(float(np.abs(a - pixels(b)).mean()), 6.0)     # (the old pictures stretched: close, not sharp)

    def test_a_small_picture_reuses_the_layers_pictures(self):
        L = self.layered
        L.render(self.view(), 0, W, H)
        n = L.drawn
        small = L.render(self.view(), 0, W // 8, H // 8, reuse=True)
        self.assertEqual(L.drawn, n)
        a = pixels(self.whole.render(self.view(), 0, W // 8, H // 8, alpha=True))
        self.assertEqual(pixels(small).shape, a.shape)
        self.assertLess(float(np.abs(a - pixels(small)).mean()), 8.0)
        c = self.lvl["tracks"][5]["clips"][0]                         # a layer changed since: that one is drawn, small
        edit.set_param(self.lvl, c["id"], "transform", "x", c["transform"]["x"] - 0.3)
        L.render(self.view(), 0, W // 8, H // 8, reuse=True)
        self.assertEqual(L.drawn, n + 1)

    def test_a_layer_too_big_to_keep_whole_is_drawn_by_part(self):
        old = layerpictures.UNIT_PX
        layerpictures.UNIT_PX = 20000
        self.addCleanup(setattr, layerpictures, "UNIT_PX", old)
        L = self.layered
        for part in ((0.1, 0.1, 0.5, 0.5), (0.4, 0.3, 0.9, 0.8), (0.1, 0.1, 0.5, 0.5)):
            a = self.whole.render(self.view(), 0, W, H, alpha=True, region=part)
            self.same(a, L.render(self.view(), 0, W, H, region=part), levels=1, most=a.width() * a.height() // 100)

    def test_a_stamp_spares_looking_through_tracks_that_are_the_same_objects(self):
        L = self.layered
        calls = []
        real = layerpictures.digest
        layerpictures.digest = lambda *a: (calls.append(1), real(*a))[1]
        self.addCleanup(setattr, layerpictures, "digest", real)
        v = self.view()
        L.render(v, 0, W, H, stamp=1)
        n = len(calls)
        L.render(v, 0, W, H, stamp=1)
        self.assertLess(len(calls) - n, 3)                            # (only the view's own, not every track)
        c = self.lvl["tracks"][10]["clips"][0]
        edit.set_param(self.lvl, c["id"], "transform", "x", c["transform"]["x"] + 0.2)      # changed in place: another stamp
        self.same(self.whole.render(v, 0, W, H, alpha=True), L.render(v, 0, W, H, stamp=2))


class Snapping(unittest.TestCase):
    """canvasgeo.gap_snaps leaves out only what _snap would not take."""

    @staticmethod
    def every(lo, hi, clo, chi, rects, tol):
        """gap_snaps as it was: every gap between two other clips."""
        def across(p, q):
            return (max(p[0], q[0]) + min(p[1], q[1])) / 2
        w, me = hi - lo, (clo, chi)
        row = [o for o in rects if o[3] > clo and o[2] < chi]
        left = max((o for o in row if o[1] <= lo + tol), key=lambda o: o[1], default=None)
        right = min((o for o in row if o[0] >= hi - tol), key=lambda o: o[0], default=None)
        out = []
        if left and right and right[0] - left[1] >= w:
            nl = (left[1] + right[0] - w) / 2
            out.append((nl, [(left[1], nl, across(me, left[2:])), (nl + w, right[0], across(me, right[2:]))]))
        for p in rects:
            q = min((o for o in rects if o[0] > p[1] and o[3] > p[2] and o[2] < p[3]), key=lambda o: o[0], default=None)
            if q is None or (p is left and q is right):
                continue
            g, seg = q[0] - p[1], (p[1], q[0], across(p[2:], q[2:]))
            if left:
                out.append((left[1] + g, [(left[1], left[1] + g, across(me, left[2:])), seg]))
            if right:
                out.append((right[0] - g - w, [(right[0] - g, right[0], across(me, right[2:])), seg]))
        return out

    def test_what_snap_takes_is_the_same(self):
        rnd = random.Random(7)
        for _ in range(300):
            rects = []
            for _i in range(rnd.randrange(0, 14)):
                x, y = rnd.randrange(0, 60) * 10, rnd.randrange(0, 40) * 10
                rects.append((x, x + rnd.randrange(1, 12) * 10, y, y + rnd.randrange(1, 12) * 10))
            lo, clo = rnd.randrange(0, 600), rnd.randrange(0, 400)
            hi, chi = lo + rnd.randrange(10, 120), clo + rnd.randrange(10, 120)
            tol = rnd.choice((3.0, 8.0))
            want = [c for c in self.every(lo, hi, clo, chi, rects, tol) if abs(c[0] - lo) < tol]
            got = [c for c in canvasgeo.gap_snaps(lo, hi, clo, chi, rects, tol) if abs(c[0] - lo) < tol]
            self.assertEqual(got, want)


class BoxesOncePerScene(unittest.TestCase):
    def setUp(self):
        root, kid = shapes(6)
        self.view = document.artboard_view(root, kid)
        self.pv = Preview(interactive=True)
        self.addCleanup(self.pv.deleteLater)
        self.pv.set_scene(self.view, 0, None)
        self.calls = []
        real = self.pv._visible_boxes
        self.pv._visible_boxes = lambda: (self.calls.append(1), real())[1]

    def test_without_a_stamp_every_call_measures_as_kiasecut_does(self):
        self.pv.visible_boxes()
        self.pv.visible_boxes()
        self.assertEqual(len(self.calls), 2)

    def test_with_a_stamp_once_per_scene_selection_and_stamp(self):
        stamp = [0]
        self.pv.boxes_stamp = lambda: stamp[0]
        a = self.pv.visible_boxes()
        b = self.pv.visible_boxes()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([x.clip["id"] for x in a], [x.clip["id"] for x in b])
        self.assertIsNot(a, b)                                       # (a list of the caller's own)
        stamp[0] = 1
        self.pv.visible_boxes()
        self.assertEqual(len(self.calls), 2)
        self.pv.selected_ids = {a[0].clip["id"]} if a else set()
        self.pv.visible_boxes()
        self.assertEqual(len(self.calls), 3 if a else 2)
        self.pv.view = dict(self.pv.view)                            # (another view: a refresh)
        self.pv.visible_boxes()
        self.assertEqual(len(self.calls), 4 if a else 3)

    def test_with_a_stamp_a_track_that_did_not_change_keeps_its_boxes(self):
        stamp = [0]
        self.pv.boxes_stamp = lambda: stamp[0]
        fresh = lambda: [(b.clip["id"], round(b.cx, 3), round(b.cy, 3), round(b.w, 3)) for b in self.pv._visible_boxes()]
        before = self.pv.visible_boxes()
        tracks = self.view["tracks"]
        moved = tracks[3]["clips"][0]
        moved["transform"]["x"] += 0.25                              # (in place, as an edit does)
        stamp[0] = 1
        after = self.pv.visible_boxes()
        self.assertEqual([(b.clip["id"], round(b.cx, 3), round(b.cy, 3), round(b.w, 3)) for b in after],
                         (self.pv._track_boxes.clear(), fresh())[1])  # (the same as measured from nothing)
        same = {b.clip["id"] for a, b in zip(before, after) if a is b}
        self.assertNotIn(moved["id"], same)
        self.assertEqual(len(same), len(after) - 1)                  # (only the moved layer's box made again)
        twin = dict(moved, transform=dict(moved["transform"]))        # (an undo: equal content, other objects)
        tracks[3]["clips"][0] = twin
        stamp[0] = 2
        b = next(b for b in self.pv.visible_boxes() if b.clip["id"] == twin["id"])
        self.assertIs(b.clip, twin)


if __name__ == "__main__":
    unittest.main()
