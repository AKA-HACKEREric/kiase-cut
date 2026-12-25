"""壓力測試 - 路徑運算群組 + 路徑 (the Lunacy nightmare): boolean groups nested 4 - 6 deep (union of a subtract of an intersect ...),
every level moved, turned and scaled unevenly, their operands pen paths with hundreds of points, self-crossing stars, flat
(zero-area) paths, coincident edges, single points, holes, shapes and texts. Then the operands' paths and the groups'
transforms are edited at random (seeded: the seed is printed; KIASECUT_STRESS_SEED=<n> runs it again). Checked: nothing
raises, the CPU picture is finite and the same for the same project, the GPU one is close to it, save -> load gives the same
project and picture, undo brings back every earlier state, redo every later one, and a clip inside the nest follows the
mouse on the canvas, and so do a path's points inside it."""
import math
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, pathops, project, render  # noqa: E402
import stresskit as sk  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 192, 108
SCENES = int(os.environ.get("KIASECUT_STRESS_SCENES", "6"))
EDITS = int(os.environ.get("KIASECUT_STRESS_EDITS", "40"))

try:
    from kiasecut import glrender
    _probe = glrender.GLRenderer()
    _probe.render(sk.project_of([sk.shape("probe")]), 0, 8, 8)
    HAVE_GL = not _probe.errors
except Exception:
    HAVE_GL = False


def cpu(p, w=W, h=H):
    r = render.Renderer()
    img = sk.pixels(r.render(p, 0, w, h))
    return img, r.errors


def lit(img):
    return img[..., :3].max(axis=2) > 60


def grown(mask, r=1):
    """mask with every lit pixel's neighbours (r px) lit too."""
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(mask, dy, 0), dx, 1)
    return out


def apart(a, b):
    """Lit pixels of a or b more than a pixel away from anything lit in the other (anti-aliased edges left out)."""
    return int((a & ~grown(b)).sum() + (b & ~grown(a)).sum())


def mouse(pv, kind, pt, mods=Qt.NoModifier):
    r = pv._rect()
    w = QPointF(r.x() + pt.x() / pv.W * r.width(), r.y() + pt.y() / pv.H * r.height())
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, w, w, Qt.NoButton if kind == "move" else Qt.LeftButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    {"press": pv.mousePressEvent, "move": pv.mouseMoveEvent, "release": pv.mouseReleaseEvent}[kind](e)


def drag(pv, a, b, steps=5):
    mouse(pv, "press", a)
    for i in range(1, steps + 1):
        mouse(pv, "move", a + (b - a) * (i / steps), Qt.ControlModifier)      # (Ctrl: no snapping)
    mouse(pv, "release", b, Qt.ControlModifier)


# -- random edits ------------------------------------------------------------------------------------------------------
def edit_path(rng, p, cid):
    """Move, add or take away nodes of path clip cid's first part (in its own 0 - 1 frame), sometimes to something nasty."""
    c = edit.find(p, cid)[1]
    paths = [{"nodes": [list(n) for n in s["nodes"]], "closed": s["closed"]} for s in c["asset"]["paths"]]
    sub = paths[0]["nodes"]
    roll = rng.random()
    if roll < 0.5 and sub:
        for n in rng.sample(sub, min(len(sub), rng.randint(1, 5))):
            n[0] += rng.uniform(-0.6, 0.6)
            n[1] += rng.uniform(-0.6, 0.6)
    elif roll < 0.7:
        i = rng.randrange(len(sub) + 1)
        sub.insert(i, [rng.uniform(-0.5, 1.5), rng.uniform(-0.5, 1.5), 0.0, 0.0, 0.0, 0.0])
    elif roll < 0.8 and len(sub) > 2:
        del sub[rng.randrange(len(sub))]
    elif roll < 0.9:                                    # every node on one spot: no area
        for n in sub:
            n[:2] = [0.5, 0.5]
    else:                                               # a coincident copy of itself as a second part
        paths.append({"nodes": [list(n) for n in sub], "closed": paths[0]["closed"]})
    edit.set_param(p, cid, "asset", "paths", paths)


def random_edit(rng, p, groups, operands):
    """One random edit of the nest (a function for History.do and its label)."""
    kind = rng.choice(("path", "path", "operand_tf", "group_tf", "group_tf", "op", "op_off", "time"))
    if kind == "path":
        ids = [cid for cid in operands if (edit.find(p, cid)[1].get("asset") or {}).get("family") == "path"]
        if ids:
            cid = rng.choice(ids)
            return f"path {cid}", lambda q: edit_path(rng, q, cid)
        kind = "operand_tf"
    if kind == "operand_tf":
        cid = rng.choice(operands)
        key, val = rng.choice((("x", rng.uniform(-1, 1)), ("y", rng.uniform(-1, 1)), ("rotation", rng.uniform(-720, 720)),
                               ("scale", rng.uniform(0.05, 3.0))))
        return f"{cid}.{key}", lambda q: edit.set_param(q, cid, "transform", key, val)
    gid = rng.choice(groups)
    if kind == "group_tf":
        vals = sk.random_transform(rng)
        return f"{gid} transform", lambda q: [edit.set_param(q, gid, "transform", k, v) for k, v in vals.items()]
    if kind == "op":
        op = rng.choice(sk.OPS)
        return f"{gid} {op}", lambda q: edit.set_group_boolean(q, gid, op)
    if kind == "op_off":
        return f"{gid} off", lambda q: edit.set_group_boolean(q, gid, None)
    cid = rng.choice(operands)
    to = rng.randrange(0, sk.S)
    return f"move {cid}", lambda q: edit.move(q, cid, to)


class Nightmare(unittest.TestCase):
    def scenes(self, name):
        rng, seed = sk.seeded(name)
        for i in range(SCENES):
            depth = 4 + i % 3
            p, groups, operands = sk.nested_booleans(rng, depth=depth, per_level=rng.choice((1, 2, 3)))
            yield rng, seed, i, p, groups, operands

    def test_renders_finite_stable_and_gpu_close(self):
        for rng, seed, i, p, groups, operands in self.scenes("render"):
            with self.subTest(seed=seed, scene=i):
                with sk.Timer() as t:
                    a, errors = cpu(p)
                self.assertEqual(errors, [])
                self.assertLess(t.secs, 20.0, "one small CPU frame of the nest took too long")
                b, _ = cpu(p)
                self.assertTrue(np.array_equal(a, b), "the same project drew two different pictures")
                if HAVE_GL:
                    g = glrender.GLRenderer()
                    c = sk.pixels(g.render(p, 0, W, H))
                    self.assertEqual(g.errors, [])
                    la, lc = lit(a), lit(c)
                    # (beyond anti-aliased edges, the thin slivers of self-crossing paths may still differ a little)
                    self.assertLessEqual(apart(la, lc), max(40, 0.05 * int((la | lc).sum())), "GPU and CPU disagree on the nest")

    def test_save_load_round_trip(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for rng, seed, i, p, groups, operands in self.scenes("save"):
            with self.subTest(seed=seed, scene=i):
                path = os.path.join(d, f"n{i}.kiasecut.json")
                project.save(p, path)
                q = project.load(path)
                path2 = os.path.join(d, f"n{i}b.kiasecut.json")
                project.save(q, path2)
                r = project.load(path2)
                self.assertEqual(sk.canonical(q), sk.canonical(r), "a second save -> load changed the project")
                self.assertEqual(sk.canonical(p), sk.canonical(q), "save -> load changed the project")
                self.assertTrue(np.array_equal(cpu(p)[0], cpu(q)[0]), "save -> load changed the picture")

    def test_random_edits_undo_all_and_redo_all(self):
        for rng, seed, i, p, groups, operands in self.scenes("undo"):
            with self.subTest(seed=seed, scene=i):
                hist = edit.History(p, limit=10 ** 6)
                states, pics, labels = [sk.canonical(p)], [cpu(p)[0]], []
                for n in range(EDITS):
                    label, fn = random_edit(rng, p, groups, operands)
                    try:
                        hist.do(label, fn)
                    except edit.EditError:
                        self.assertEqual(sk.canonical(p), states[-1], f"a refused edit ({label}) left something behind")
                        continue
                    labels.append(label)
                    states.append(sk.canonical(p))
                    img, errors = cpu(p)
                    self.assertEqual(errors, [], f"after {labels}")
                    pics.append(img)
                for k in range(len(states) - 1, 0, -1):
                    self.assertIsNotNone(hist.undo())
                    self.assertEqual(sk.canonical(p), states[k - 1], f"undo of step {k} ({labels[k - 1]})")
                self.assertIsNone(hist.undo())
                self.assertTrue(np.array_equal(cpu(p)[0], pics[0]), "undo all: not the first picture")
                for k in range(1, len(states)):
                    self.assertIsNotNone(hist.redo())
                    self.assertEqual(sk.canonical(p), states[k], f"redo of step {k} ({labels[k - 1]})")
                self.assertTrue(np.array_equal(cpu(p)[0], pics[-1]), "redo all: not the last picture")

    def test_nasty_operands_alone(self):
        """Each nasty path kind as the only operand, and against a rectangle, with every operation."""
        rng, _ = sk.seeded("nasty")
        for kind in ("many", "star", "flat", "coincident", "point", "holes", "smooth"):
            for op in sk.OPS:
                with self.subTest(kind=kind, op=op):
                    p = sk.project_of([sk.path_clip("a", sk.random_paths(rng, kind)), sk.shape("b", w=600, h=400)])
                    g = edit.make_group(p, p, ["a", "b"])
                    edit.set_group_boolean(p, g["id"], op)
                    g["transform"].update(sk.random_transform(rng))
                    img, errors = cpu(p)
                    self.assertEqual(errors, [])
                    self.assertTrue(np.array_equal(img, cpu(p)[0]))


def crossing(n, op, rng=None):
    """A boolean group (op) of a path of n points where each edge crosses most others, and a rectangle."""
    pts = [(960 + 400 * math.cos(a * 2.618), 540 + 400 * math.sin(a * 2.618)) for a in range(n)]
    p = sk.project_of([sk.path_clip("a", [sk.polygon(pts)]), sk.shape("b", w=900, h=500)])
    g = edit.make_group(p, p, ["a", "b"])
    edit.set_group_boolean(p, g["id"], op)
    if rng is not None:
        g["transform"].update(sk.random_transform(rng))
    return p, g


@unittest.skipUnless(pathops.available(), "pyclipper is not installed: Qt's booleans (minutes for these) are used")
class SelfCrossing(unittest.TestCase):
    """路徑運算 of a path that crosses itself everywhere: with Qt's booleans 200 points took ~0.4 s, 400 ~4 s, 800 ~30 s,
    1500 minutes - and the whole program stood still. pathops (Clipper) must keep them quick."""

    # What LIMIT_800 is there to catch: a boolean that is worked out the slow way again (Qt's took ~30 s for these 800 points,
    # and the program stood still for as long). It is not a measure of speed: about three times what CI usually takes for the
    # slowest operation (xor), as a whole number. Measured on CI on 2026-12-25: 1.0048 s on a slow machine (over the 1 s that was
    # the limit), 0.45 s on a quick one. The runs before kept no time; from their seeds and how fast each machine was, the usual
    # is estimated at 0.55 - 0.75 s. (Every run's report has the times now: "[stress] self-crossing 800, xor".)
    LIMIT_800 = 2.0

    def test_800_points_every_op_is_quick(self):
        rng, seed = sk.seeded("self-crossing 800")
        for op in sk.OPS:
            with self.subTest(op=op, seed=seed):
                p, _ = crossing(800, op, rng)
                pathops.forget()                            # (worked out, not kept from before)
                with sk.Timer() as t:
                    img, errors = cpu(p, 320, 180)
                self.assertEqual(errors, [])
                print(f"[stress] self-crossing 800, {op}: {t.secs:.2f} s", file=sys.stderr)    # (kept in CI's report)
                self.assertLess(t.secs, self.LIMIT_800, f"{op} of an 800-point self-crossing path took {t.secs:.2f} s")
                self.assertTrue(lit(img).any())

    def nest_1500(self, rng):
        """A 4-deep nest whose deepest operand is a 1500-point path crossing itself everywhere."""
        p, groups, operands = sk.nested_booleans(rng, depth=4, per_level=1)
        c = edit.find(p, operands[0])[1]
        pts = [(960 + 400 * math.cos(a * 2.618), 540 + 400 * math.sin(a * 2.618)) for a in range(1500)]
        fresh = sk.path_clip(c["id"], [sk.polygon(pts)])
        c["asset"], c["media"], c["type"] = fresh["asset"], fresh["media"], "image"
        c.pop("text", None)
        return p

    def draw_nest_in_time(self, p, seed):
        pathops.forget()
        with sk.Timer() as t:
            _, errors = cpu(p)
        self.assertEqual(errors, [], f"seed {seed}")
        self.assertLess(t.secs, 30.0, f"seed {seed}")          # (stuck, it was 45 s and more; ~11 s on a slow CI machine)

    def test_1500_points_in_a_nest(self):
        rng, seed = sk.seeded("self-crossing nest")
        self.draw_nest_in_time(self.nest_1500(rng), seed)

    def test_1500_points_in_a_nest_known_seeds(self):
        """Seeds that once took long: 392395135 hung main's CI (> 600 s: Clipper's union with a result of a million
        points), 28 took 45 s and 255 80 s on the way to the fix. 300 seeds: median 2 s, the slowest 7 s (cloud box)."""
        import random
        for seed in (392395135, 28, 255):
            with self.subTest(seed=seed):
                self.draw_nest_in_time(self.nest_1500(random.Random(seed)), seed)

    def test_an_unchanged_group_is_worked_out_once(self):
        """Frame after frame of the same group: one boolean; a change of an operand: one more."""
        p, g = crossing(400, "xor")
        pathops.forget()
        before = pathops.stats["clipper"]
        r = render.Renderer()
        for _ in range(5):
            r.render(p, 0, 320, 180)
        self.assertEqual(pathops.stats["clipper"] - before, 1)
        edit.set_param(p, "b", "transform", "x", 0.1)
        for _ in range(5):
            r.render(p, 0, 320, 180)
        self.assertEqual(pathops.stats["clipper"] - before, 2)

    def test_the_same_as_qt_for_a_small_one(self):
        """(Where Qt is quick enough to ask: the same picture but for anti-aliased edges.)"""
        rng, seed = sk.seeded("self-crossing small")
        for op in sk.OPS:
            with self.subTest(op=op, seed=seed):
                p, _ = crossing(60, op, rng)
                keep = pathops.pyclipper
                pathops.pyclipper = None
                try:
                    pathops.forget()
                    want = lit(cpu(p, 480, 270)[0])
                finally:
                    pathops.pyclipper = keep
                    pathops.forget()
                got = lit(cpu(p, 480, 270)[0])
                self.assertLessEqual(apart(want, got), 10)


class CanvasInTheNest(unittest.TestCase):
    """The canvas tools on an operand 4 levels down a nest of turned, unevenly scaled boolean groups."""

    def setUp(self):
        from kiasecut.ui.preview import Preview
        rng, self.seed = sk.seeded("canvas")
        self.pv = Preview()
        self.pv.resize(960, 540)
        self.got = []
        self.pv.paramsCommitted.connect(lambda cid, g, vals: self.got.append((cid, g, dict(vals))))
        self.pv.movesCommitted.connect(lambda moves: self.got.append(("moves", moves)))
        for _ in range(50):                                # (a nest whose deepest operand shows well inside the canvas: the
            self.p, self.groups, self.operands = sk.nested_booleans(rng, depth=4, per_level=1)     # mouse is on the preview)
            for cid in self.operands:
                edit.find(self.p, cid)[1]["transform"]["scale"] = 0.4
            self.innermost = self.operands[0]              # (in the deepest group)
            c = self.centre(self.innermost)
            pts = self.box(self.innermost).corners()        # (and big enough there that its centre is not under a handle)
            side = min(math.hypot(pts[1].x() - pts[0].x(), pts[1].y() - pts[0].y()),
                       math.hypot(pts[3].x() - pts[0].x(), pts[3].y() - pts[0].y()))
            if 200 < c.x() < 1720 and 200 < c.y() < 880 and side > 160:
                break

    def apply(self):
        last = self.got[-1]
        items = last[1].items() if last[0] == "moves" else [(last[0], None)]
        for cid, vals in items:
            if vals is None:
                cid, g, vals = last
                groups = vals.items() if g == "multi" else [(g, vals)]
            else:
                groups = [("transform", vals)]
            for g, vv in groups:
                for k, v in vv.items():
                    edit.set_param(self.p, cid, g, k, v)

    def box(self, cid):
        self.pv.set_scene(self.p, 0, cid)
        b = self.pv.selected_box()
        self.assertIsNotNone(b, f"seed {self.seed}: {cid} has no box on the canvas")
        return b

    def centre(self, cid):
        b = self.box(cid)
        return b.cmap(QPointF(b.cx, b.cy)) if getattr(b, "pxf", None) is not None else QPointF(b.cx, b.cy)

    def test_drag_an_operand_deep_in_the_nest(self):
        c0 = self.centre(self.innermost)
        to = c0 + QPointF(60.0, -35.0)
        drag(self.pv, c0, to)
        self.assertTrue(self.got, f"seed {self.seed}: the drag made no edit")
        self.apply()
        c1 = self.centre(self.innermost)
        self.assertLess(math.hypot(c1.x() - to.x(), c1.y() - to.y()), 1.5, f"seed {self.seed}: {c1} is not at {to}")
        self.assertEqual(cpu(self.p)[1], [])

    def test_drag_then_undo_is_the_same_project(self):
        hist = edit.History(self.p)
        before = sk.canonical(self.p)
        c0 = self.centre(self.innermost)
        drag(self.pv, c0, c0 + QPointF(-40.0, 25.0))
        self.assertTrue(self.got)
        hist.do("drag", lambda q: self.apply())
        self.assertNotEqual(sk.canonical(self.p), before)
        hist.undo()
        self.assertEqual(sk.canonical(self.p), before)

    def path_operand(self):
        """An operand of the nest made a plain closed path (a pentagon), as its id."""
        cid = self.innermost
        c = edit.find(self.p, cid)[1]
        fresh = sk.path_clip(cid, [sk.polygon([(960 + 150 * math.cos(a), 540 + 150 * math.sin(a))
                                               for a in (2 * math.pi * k / 5 for k in range(5))])])
        c["asset"], c["media"] = fresh["asset"], fresh["media"]
        c.pop("text", None)
        c["type"] = "image"
        return cid

    def test_edit_path_points_inside_the_nest(self):
        cid = self.path_operand()
        box = self.box(cid)
        self.assertTrue(self.pv.pen_edit(box), "pen_edit refused a path inside transformed groups")
        node = self.pv.pen["paths"][0]["nodes"][0]
        at = QPointF(node[0], node[1])
        to = at + QPointF(30.0, 20.0)
        drag(self.pv, at, to)
        self.assertTrue(self.got)
        self.apply()
        self.pv.pen_end()
        box = self.box(cid)
        self.pv.pen_edit(box)
        n0 = self.pv.pen["paths"][0]["nodes"][0]
        self.assertLess(math.hypot(n0[0] - to.x(), n0[1] - to.y()), 1.5)

    def test_random_point_edits_inside_the_nest_undo(self):
        cid = self.path_operand()
        rng, seed = sk.seeded("canvas points")
        hist = edit.History(self.p)
        states = [sk.canonical(self.p)]
        for _ in range(10):
            box = self.box(cid)
            self.assertTrue(self.pv.pen_edit(box))
            nodes = self.pv.pen["paths"][0]["nodes"]
            n = rng.choice(nodes)
            at = QPointF(n[0], n[1])
            self.got.clear()
            drag(self.pv, at, at + QPointF(rng.uniform(-80, 80), rng.uniform(-80, 80)))
            self.pv.pen_end()
            if self.got:
                hist.do("point", lambda q: self.apply())
                states.append(sk.canonical(self.p))
                self.assertEqual(cpu(self.p)[1], [])
        self.assertGreater(len(states), 1)
        for k in range(len(states) - 1, 0, -1):
            hist.undo()
            self.assertEqual(sk.canonical(self.p), states[k - 1])


if __name__ == "__main__":
    unittest.main()
