"""移動路線 (kiasecut/motiontrail.py, kiasecut/ui/motion_trail.py): the way the selected clips go is where the renderer has them at each frame -
whatever moves them -, with a dot at each keyframe of 位置; it is worked out once, off the interface's thread, and only the preview has it."""
import base64
import copy
import math
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests  # noqa: E402,F401  (a home of its own)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from unittest import mock  # noqa: E402

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, QSettings  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, canvasgeo, curves, edit, layoutrun, lfo, library, liveedit, motiontrail, parenting, pathfollow, project, render, workspace  # noqa: E402
from kiasecut.ui import habits, motion_trail, settings_dialog  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
W, H, FPS = 640, 360, 30
EASED = {"keys": [[0, -0.6, 0, 0, 300_000, 0.9], [S, 0.6, -400_000, 0, 0, 0]]}


def keys(*pairs):
    return {"keys": [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in pairs]}


def box(cid, start=0, dur=4 * S, size=20, color="#ffffff", **tf):
    a = assets.make(assets.get("solid.2"), color, "#000000", size, size)
    a["color"] = color
    return {"id": cid, "type": "image", "name": cid, "start_us": start, "duration_us": dur, "source_start_us": 0, "asset": a,
            "media": {"path": "", "width": size, "height": size},
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0, **tf}}


def made(*clips, **more):
    """A project of these clips, each on a track of its own, the first at the bottom."""
    p = project.new(W, H, FPS)
    p.update(more)
    p["tracks"] = [{"id": f"t{i}", "kind": "video", "name": "v", "clips": [c]} for i, c in enumerate(clips)]
    p = project.link(p)
    project.refresh_duration(p)
    return p


def view_of(p):
    """What the renderer is given (MainWindow.snapshot)."""
    v = copy.deepcopy(p)
    pathfollow.resolve(v)
    return v


def rows_of(view, cid, lo=0, hi=None):
    tr = motiontrail.Trails(view)
    hi = tr.frames - 1 if hi is None else hi
    for n in tr.parts_of(lo, hi):
        tr.fill({cid}, n)
    if cid in tr.still:
        return None
    rows = tr.points(cid, lo, hi)
    return rows if motiontrail.moves(rows) else None


class Drawn(unittest.TestCase):
    """The way against what the renderer does: the numbers it places the clip by, and the pixels."""

    def check(self, p, cid="a", frames=range(0, 60, 7), numbers=True):
        """numbers False: only the pixels."""
        seen = 0
        view = view_of(p)
        rows = rows_of(view, cid)
        self.assertIsNotNone(rows)
        r, was = render.Renderer(None), render.Renderer.paint_body
        for f in frames:
            placed = []

            def paint_body(me, q, c, cw, ch, t, *a, **k):
                placed.append((c, t, cw, ch))
                return was(me, q, c, cw, ch, t, *a, **k)
            with mock.patch.object(render.Renderer, "paint_body", paint_body):
                img = r.render(view, f, W, H)
            self.assertEqual(r.errors, [])
            mine = [q for q in placed if q[0]["id"] == cid]
            if not mine:
                self.assertTrue(np.isnan(rows[f]).all(), f)
                continue
            (c, t, cw, ch), = mine
            x, y = cw / 2 + curves.value(c["transform"]["x"], t) * cw / 2, ch / 2 - curves.value(c["transform"]["y"], t) * ch / 2
            groups = [q for q in placed if project.is_group(q[0])]
            for g, gt, gw, gh in sorted(groups, key=lambda q: -self.depth(view, q[0]["id"])):
                if any(k["id"] == cid for k in project.walk_clips(g["tracks"])):
                    q = canvasgeo.group_xf(g, gw, gh, gt).map(x, y)
                    x, y = q
            if numbers:
                self.assertLess(math.hypot(rows[f, 0] - x, rows[f, 1] - y), 1e-9 if groups else 1e-12, f)
            else:
                x, y = rows[f, :2]
            if 16 < x < W - 16 and 16 < y < H - 16:                   # (all of it is on the canvas)
                seen += 1
                rgb = img.convertToFormat(QImage.Format_RGB888)
                a = np.frombuffer(rgb.constBits(), np.uint8).reshape(H, W, 3)
                yy, xx = np.nonzero((a[..., 0] > 128) & (a[..., 1] > 128))
                self.assertTrue(len(xx), f)
                self.assertLess(math.hypot(xx.mean() + 0.5 - x, yy.mean() + 0.5 - y), 1.0, f)
        self.assertGreater(seen, 3)
        return rows

    def depth(self, view, gid):
        def look(tracks, d):
            for t in tracks:
                for c in t["clips"]:
                    if c["id"] == gid:
                        return d
                    if project.is_group(c) and (got := look(c["tracks"], d + 1)) is not None:
                        return got
        return look(view["tracks"], 0)

    def test_keyframes_with_an_ease(self):
        rows = self.check(made(box("a", x=EASED, y=keys((0, 0.5), (S, -0.5)))))
        self.assertGreater(rows[29, 0] - rows[0, 0], 300)
        steps = np.diff(rows[:30, 0])
        self.assertGreater(steps.max(), 2 * steps.min())              # (eased: not even)

    def test_an_lfo(self):
        c = box("a")
        c.update(expr={"transform.x": lfo.make(rate=0.5, amp=0.5), "transform.y": "0.4 * Math.sin(time)"})
        rows = self.check(made(c))
        self.assertGreater(np.ptp(rows[:, 0]), 100)

    def test_an_lfo_that_reads_the_parameter_rack(self):
        c = box("a")
        c.update(expr={"transform.x": "k"})
        self.check(made(c, rack=[{"id": "r", "name": "k", "value": keys((0, -0.5), (2 * S, 0.5))}]))

    def test_a_path_that_is_followed(self):
        path = box("path")
        path["asset"], _at = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [300, 0, 0, 0, 0, 0], [300, 200, 0, 0, 0, 0]], "closed": False}])
        path["transform"]["opacity"] = 0.0
        p = made(path, box("a"))
        edit.set_path_follow(p, "a", "path")
        edit.find(p, "a")[1]["transform"]["path_progress"] = keys((0, 0.0), (2 * S, 1.0))
        rows = self.check(p)
        self.assertGreater(np.ptp(rows[:, 1]), 50)

    def test_a_parent(self):
        p = made(box("boss", color="#0000ff", x=keys((0, -0.5), (2 * S, 0.3)), rotation=keys((0, 0.0), (2 * S, 180.0))), box("a", y=0.4))
        parenting.bind(p["tracks"], "a", "boss", 0, W, H)
        rows = self.check(p)
        self.assertGreater(np.ptp(rows[:, 1]), 50)

    def grouped(self, *clips, **tf):
        p = made(*clips)
        g = edit.make_group(p, p, [c["id"] for c in clips])
        g["transform"].update(tf)
        return p, g

    def test_in_a_group_that_moves_turns_and_plays_faster(self):
        p, g = self.grouped(box("a", x=EASED), x=keys((0, 0.0), (2 * S, 0.3)), rotation=30.0, scale=0.8)
        g["speed"], g["duration_us"] = 2.0, 2 * S
        self.assertEqual(project.speed(g), 2.0)
        rows = self.check(p)
        self.assertAlmostEqual(rows[15, 2], S, delta=1)                # (its second is over in half a one)

    def test_in_groups_in_groups(self):
        p, g = self.grouped(box("a", x=EASED), rotation=keys((0, 0.0), (2 * S, 90.0)))
        g2 = edit.make_group(p, p, [g["id"]])
        g2["transform"].update(scale=0.5, x=0.2)
        self.check(p)

    def test_in_a_group_that_goes_with_its_bottom_clip(self):
        """(中心點跟隨最下層物件: the renderer moves its painter, not the clip's numbers)"""
        p, g = self.grouped(box("boss", color="#0000ff", x=EASED), box("a", y=0.4), rotation=20.0)
        g["compound"]["anchor"] = True
        rows = self.check(p, numbers=False)
        self.assertGreater(np.ptp(rows[:, 0]), 100)
        p = made(box("boss", color="#0000ff", x=EASED), box("a", y=0.4))
        inner = edit.make_group(p, p, ["a"])                           # (a group is moved along as well)
        g = edit.make_group(p, p, ["boss", inner["id"]])
        g["compound"]["anchor"] = True
        self.check(p, numbers=False)

    def test_in_an_auto_layout(self):
        late = box("late", S, 3 * S, color="#0000ff", size=60)
        p, g = self.grouped(late, box("a"))
        g["compound"]["auto_layout"] = {"basis": layoutrun.OWN, "dir": "row", "gap": 10, "pad": [0, 0, 0, 0], "align": ["center", "center"],
                                        "size": ["hug", "hug"], "at": [W / 2, H / 2], "slide_us": 300_000}
        for c in project.walk_clips(g["tracks"]):
            c["layout"] = {"base": [1.0, 1.0]}
        rows = self.check(p, frames=range(20, 50, 3))
        self.assertGreater(np.ptp(rows[:, 0]), 20)                    # (it makes room, on its way for 0.3 s)
        self.assertGreater(len(set(np.round(rows[:, 0], 3))), 4)

    def test_a_clip_that_plays_faster(self):
        c = box("a", x=EASED)
        c["speed"] = 2.0
        self.check(made(c))

    def test_steps_and_a_freeze(self):
        c = box("a", x=EASED)
        c["effects"] = [{"id": "e", "filter": project.TIME_FILTER, "on": True, "params": {"fps": 6.0}}]
        rows = self.check(made(c))
        self.assertLess(len(set(rows[:30, 0])), 8)

    def test_in_an_opened_compound(self):
        """The view of an open compound is a level of its own: its canvas, its clips."""
        from kiasecut import session
        p = made(box("a", x=EASED), box("b"))
        kid = project.new_compound_id(p)
        p["compounds"][kid] = {"name": "k", "tracks": [{"id": "in", "kind": "video", "name": "v", "clips": [box("c", x=keys((0, 0.0), (S, 1.0)))]}],
                               "width": 200, "height": 100, "duration_us": 4 * S}
        c = {"id": "k", "type": "compound", "name": "k", "compound_id": kid, "start_us": S, "duration_us": 2 * S, "source_start_us": 0,
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        p["tracks"].append({"id": "tk", "kind": "video", "name": "v", "clips": [c]})
        project.link(p)
        view = session.level_view(p, ["k"], p["compounds"][kid])
        rows = rows_of(view_of(view), "c")
        self.assertEqual(tuple(rows[0, :2]), (100.0, 50.0))
        self.assertAlmostEqual(rows[15, 0], 150.0, delta=1e-6)
        self.assertIsNone(rows_of(view_of(p), "c"))                   # (from outside it is no clip of the level)

    def test_only_where_the_clip_shows(self):
        rows = rows_of(view_of(made(box("a", S, S, x=EASED), box("b"))), "a")
        seen = np.flatnonzero(~np.isnan(rows[:, 0]))
        self.assertEqual((seen[0], seen[-1]), (30, 59))

    def test_a_hidden_track_has_none(self):
        p = made(box("a", x=EASED))
        p["tracks"][0]["hidden"] = True
        self.assertIsNone(rows_of(view_of(p), "a"))

    def test_the_projects_frames_not_the_editors_finer_ones(self):
        v = view_of(made(box("a", x=EASED)))
        v["play_fps"], v["fps"] = 30, 120
        self.assertEqual(motiontrail.Trails(v).window(S, 1.0), (0, 60))
        self.assertEqual(rows_of(v, "a").tolist(), rows_of(view_of(made(box("a", x=EASED))), "a").tolist())


class Camera(unittest.TestCase):
    """A level is a scene when the renderers draw it as one."""

    def test_as_the_renderer_has_it(self):
        for cam in (None, {"on": False}, {"on": True}, {"on": keys((0, True), (S // 2, False), (S, True))}, "object"):
            for grouped in (False, True):
                clips = [box("a", x=EASED), box("b")]
                if cam == "object":
                    clips.append(dict(box("cam", S, S), camera={"fov": 40.0}))
                p = made(*clips)
                holder = edit.make_group(p, p, [c["id"] for c in clips]) if grouped else p
                if isinstance(cam, dict):
                    holder["camera"] = cam
                v = view_of(p)
                tr = motiontrail.Trails(v)
                for n in range(3):
                    tr.fill({"a"}, n)
                r, scene = render.Renderer(None), render.Renderer.draw_scene
                for f in (0, 10, 20, 40):
                    drawn = []
                    with mock.patch.object(render.Renderer, "draw_scene", lambda me, *a: (drawn.append(1), scene(me, *a))):
                        r.render(v, f, W, H)
                    self.assertEqual(tr.in_scene("a", f), bool(drawn), (cam, grouped, f))


class Still(unittest.TestCase):
    def test_no_way(self):
        moving = {"rotation": keys((0, 0.0), (S, 90.0)), "opacity": keys((0, 0.0), (S, 1.0))}
        for c in (box("a"), box("a", x=0.5), box("a", x=keys((0, 0.3), (S, 0.3))), box("a", **moving),
                  dict(box("a", x=EASED), type="filter"), dict(box("a", x=EASED), camera={"on": True})):
            self.assertIsNone(rows_of(view_of(made(c)), "a"))

    def test_nothing_is_worked_out_for_clips_that_cannot_move(self):
        p = made(box("a"), box("b", x=EASED))
        tr = motiontrail.Trails(view_of(p))
        tr.fill({"a"}, 0)
        self.assertEqual((tr.worked, tr.missing(frozenset({"a"}), range(8))), (0, []))

    def test_not_moving_round_the_playhead(self):
        v = view_of(made(box("a", x=EASED)))
        self.assertIsNone(rows_of(v, "a", 40, 80))
        self.assertIsNotNone(rows_of(v, "a", 20, 80))


class LaidOver(unittest.TestCase):
    """What a drag changes, laid over a view (Trails with over)."""

    def rows(self, p, view, cid, **values):
        c = edit.find(p, cid)[1]
        by = motiontrail.GoesBy(p["tracks"], frozenset({cid}))
        piece = motiontrail.own_piece(c)
        piece["transform"].update(values)
        tr = motiontrail.Trails(view, {cid: piece}, by.ways)
        for n in range(4):
            tr.fill({cid}, n)
        c["transform"].update(values)
        return tr.points(cid, 0, 59), rows_of(dict(view_of(p), editing=view.get("editing")), cid, 0, 59)

    def test_a_view_with_a_track_more(self):
        """(顯示被遮住的部分 puts one in: main_window.add_mask_ghost)"""
        p = made(box("b"), box("a", x=EASED))
        view = view_of(p)
        view["tracks"].insert(0, {"id": "~ghost", "kind": "video", "name": "", "clips": [box("b~ghost")]})
        got, want = self.rows(p, view, "a", y=0.3)
        np.testing.assert_array_equal(got, want)

    def test_on_a_reference_track_in_a_group(self):
        p = made(box("b"), box("a", x=EASED))
        g = edit.make_group(p, p, ["b", "a"])
        for track in g["tracks"]:
            track["reference"] = True
        got, want = self.rows(p, dict(view_of(p), editing=True), "a", y=0.3)
        self.assertFalse(np.isnan(want).any())
        np.testing.assert_array_equal(got, want)


class Dots(unittest.TestCase):
    def places(self, p, cid="a"):
        rows = rows_of(view_of(p), cid)
        got = motiontrail.key_places(rows, motiontrail.key_times(edit.find(p, cid)[1]))
        self.at = [i for i, _x, _y in got]
        return [(x, y) for _i, x, y in got], rows

    def test_x_and_y_have_keys_of_their_own(self):
        p = made(box("a", S // 3, 3 * S, x=keys((0, -0.5), (S, 0.5)), y=keys((0, 0.0), (S // 2, 0.5), (S, 0.0))))
        got, rows = self.places(p)
        self.assertEqual((self.at, got), ([10, 25, 40], [tuple(rows[f, :2]) for f in (10, 25, 40)]))

    def test_between_two_frames_it_is_on_the_line(self):
        got, rows = self.places(made(box("a", x=keys((0, 0.0), (510_000, 0.4), (S, 0.0)))))
        (x, y), a, b = got[1], rows[15, 0], rows[16, 0]
        self.assertAlmostEqual(x, a + (b - a) * (510_000 - 500_000) / (S / 30), delta=1e-6)
        self.assertAlmostEqual(self.at[1], 15.3)

    def test_the_keys_of_a_place_in_a_layout(self):
        self.assertEqual(motiontrail.key_times(box("a", lay_x=keys((0, 0.0), (S, 0.1)), lay_y=keys((5, 0.0)))), [0, 5, S])

    def test_out_of_the_window_there_is_none(self):
        rows = rows_of(view_of(made(box("a", x=EASED))), "a", 5, 20)
        self.assertEqual(motiontrail.key_places(rows, [0, S]), [])

    def test_in_a_group_twice_as_fast(self):
        p = made(box("a", x=keys((0, 0.0), (S, 0.5))))
        g = edit.make_group(p, p, ["a"])
        g["speed"], g["duration_us"] = 2.0, 2 * S
        got, rows = self.places(p)
        self.assertEqual(got[1], tuple(rows[15, :2]))

    def test_ticks_go_across(self):
        rows = np.array([[0, 0, 0], [0, 0, 1], [1, 0, 2], [2, 0, 3], [2, 1, 4], [2, 5, 5]], float)
        got = motiontrail.ticks(rows)
        self.assertTrue(np.allclose(np.hypot(*got.T), 1))
        self.assertTrue(np.allclose(np.abs(got[[0, 1, 2]]), (0, 1)))
        self.assertTrue(np.allclose(np.abs(got[5]), (1, 0)))
        self.assertIsNone(motiontrail.ticks(rows[:2]))

    def test_the_parts_join(self):
        """Pieces of parts, made beside each other, are the way as it is made in one."""
        times, rows = [0, 510_000, S], rows_of(view_of(made(box("a", x=keys((0, 0.0), (510_000, 0.4), (S, 0.0)), y=EASED))), "a")
        whole = motion_trail.shape_of([motion_trail.Piece(0, rows, None, None, times, 1.0)], 0, 3, 28)
        edges = range(0, len(rows), 15)
        parts = [motion_trail.Piece(i, rows[i:i + 15], rows[i - 1:i] if i else None, rows[i + 15:i + 16] if i + 15 < len(rows) else None, times, 1.0)
                 for i in edges]
        self.assertEqual(motion_trail.shape_of(parts, 0, 3, 28), whole)
        self.assertEqual((len(whole[0][0][1]), len(whole[1])), (26, 1))


class Kept(unittest.TestCase):
    def test_no_more_than_so_many_frames(self):
        tr = motiontrail.Trails(view_of(made(box("a", dur=60 * S, x=keys((0, 0.0), (60 * S, 1.0))))))
        with mock.patch.object(motiontrail, "KEPT", 4 * tr.step):
            for n in range(20):
                tr.fill({"a"}, n)
                tr.trim({"a"}, range(max(0, n - 1), n + 1))
        self.assertEqual(sorted(n for _cid, n in tr.parts), [16, 17, 18, 19])


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kiasecut.ui.main_window import MainWindow
        cls.tmp = library.norm(tempfile.mkdtemp(prefix="motiontrail-"))
        cls.file = cls.tmp + "/one/one.kiasecut.json"
        os.makedirs(cls.tmp + "/one")
        p = made(box("still"), box("a", dur=20 * S, x=keys((0, -0.6), (S, 0.6), (20 * S, 0.0))), box("b", dur=20 * S, y=keys((0, -0.6), (20 * S, 0.9))))
        workspace.ensure_info(p, cls.file)
        workspace.save(p, cls.file, backup=False)
        cls.win = w = MainWindow()
        w.resize(1200, 800)
        w.show()
        assert w.open_path(cls.file)
        cls.wait(0.4)

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close_project()
        cls.win.close()
        shutil.rmtree(cls.tmp, True)

    @staticmethod
    def wait(s=0.05):
        end = time.monotonic() + s
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.005)

    def setUp(self):
        self.trail = self.win.motion_trail
        self.went_wrong = []                                           # (an error only takes the way off: here it is a failure of the test)
        keep = mock.patch.object(motion_trail.crashreport, "write_exception", lambda what, kind, exc, *a: self.went_wrong.append(repr(exc)))
        keep.start()
        self.addCleanup(lambda: self.assertEqual(self.went_wrong, []))
        self.addCleanup(keep.stop)
        self.addCleanup(habits.state.update, dict(habits.state))
        self.select()
        self.go(0)

    def settle(self):
        """Until the player has shown its newest frame and the way is drawn."""
        end = time.monotonic() + 20
        w = self.win.player.worker
        while time.monotonic() < end:
            self.wait()
            self.win.preview.grab()
            if w.new_view is None and w.want is None and self.trail.worker.idle():
                self.wait()
                self.win.preview.grab()
                if w.new_view is None and self.trail.worker.idle():
                    return
        self.fail("not settled")

    def select(self, *ids):
        self.win.timeline.set_selection(set(ids), ids[0] if ids else None)
        self.settle()

    def go(self, frame):
        self.win.seek(frame)
        end = time.monotonic() + 20
        while self.win.pos != frame and time.monotonic() < end:
            self.wait(0.01)
        self.assertEqual(self.win.pos, frame)
        self.settle()

    def line(self, cid):
        (runs, dots) = self.trail.shapes[cid]
        (line, across), = runs
        return line, across, dots

    def test_only_what_is_selected_and_moves(self):
        self.assertEqual(self.trail.shapes, {})
        self.select("still")
        self.assertEqual(self.trail.shapes, {})
        self.select("a", "b", "still")
        self.assertEqual(set(self.trail.shapes), {"a", "b"})
        self.select("b")
        self.assertEqual(set(self.trail.shapes), {"b"})
        self.select()
        self.assertEqual(self.trail.shapes, {})
        self.assertIsNone(self.trail.trails)                          # (nor is anything kept)

    def test_three_seconds_either_side_and_as_set(self):
        self.assertEqual(habits.NUMBERS["trail_s"][0], 3.0)
        self.select("a")
        self.go(300)
        line, across, dots = self.line("a")
        self.assertEqual((line.size(), len(across), dots), (181, 181, []))
        self.go(100)
        line, across, dots = self.line("a")
        self.assertEqual((line.size(), len(dots)), (181, 1))           # (frames 10 - 190; the key at frame 30)
        self.assertEqual(dots[0], line.at(20))
        self.go(45)
        self.assertEqual((self.line("a")[0].size(), len(self.line("a")[2])), (136, 2))
        habits.state["trail_s"] = 1.0
        self.win.refresh_inspector()                                   # (as apply_settings does)
        self.settle()
        self.assertEqual(self.line("a")[0].size(), 61)

    def test_the_setting_is_kept_and_followed_at_once(self):
        tmp = tempfile.mkdtemp(prefix="motiontrail-set-")
        self.addCleanup(shutil.rmtree, tmp, True)
        store = QSettings(os.path.join(tmp, "s.ini"), QSettings.IniFormat)
        habits.load(store)
        self.assertEqual(habits.state["trail_s"], 3.0)
        for said, want in (("0", 0.5), ("99", 10.0), ("x", 3.0), ("4.5", 4.5)):
            store.setValue("habit_trail_s", said)
            habits.load(store)
            self.assertEqual(habits.state["trail_s"], want)
        habits.state["trail_s"] = 2.0
        habits.save(store)
        self.assertEqual(float(store.value("habit_trail_s")), 2.0)
        self.select("a")
        self.go(300)
        self.assertEqual(self.line("a")[0].size(), 121)
        with mock.patch.object(settings_dialog, "_store", lambda: store):
            dlg = settings_dialog.SettingsDialog(None, tmp, tmp, tmp, 5)
            self.addCleanup(dlg.deleteLater)
            dlg._build_all()
            self.assertEqual((dlg.habit_trail_s.value(), dlg.habit_trail_s.minimum(), dlg.habit_trail_s.maximum()), (2.0, 0.5, 10.0))
            dlg.habit_trail_s.setValue(5.0)
            self.assertEqual(dlg.values()["habits"]["trail_s"], 5.0)

    def test_worked_out_once_and_off_the_interfaces_thread(self):
        threads = set()
        was = motiontrail.Trails.fill

        def fill(me, ids, n):
            threads.add(threading.current_thread())
            return was(me, ids, n)
        with mock.patch.object(motiontrail.Trails, "fill", fill):
            self.go(300)
            self.select("a")
            trails, before = self.trail.trails, self.trail.trails.worked
            self.assertEqual(before, 15 * (13 + 1))                    # (181 frames lie in 13 parts of 15; one more, ahead)
            shapes = self.trail.shapes
            for _ in range(10):                                        # (painted again: mouse moves)
                self.win.preview.update()
                self.wait(0.01)
            self.assertIs(self.trail.shapes, shapes)
            for f in range(301, 310):                                  # (as it plays: within the parts there are)
                self.go(f)
            self.assertEqual(trails.worked, before)
            self.go(310)                                               # (hi = 400: into part 26, 27 is next)
            self.assertIs(self.trail.trails, trails)
            self.assertLessEqual(trails.worked, before + 15)
            for f in range(311, 341):
                self.go(f)
            self.assertEqual(trails.worked, before + 2 * 15)           # (one second on: a second's frames)
            self.assertNotIn(threading.main_thread(), threads)
            self.win.apply("x", lambda level: edit.set_param(level, "a", "transform", "y", 0.25))
            self.settle()
            self.assertIsNot(self.trail.trails, trails)
            self.assertAlmostEqual(self.line("a")[0].at(0).y(), H / 2 - 0.25 * H / 2)
            self.win.do_undo()

    # -- while something is dragged
    def ways(self):
        """What is drawn, as numbers."""
        return {cid: ([([(q.x(), q.y()) for q in line], [(t.x1(), t.y1(), t.x2(), t.y2()) for t in across]) for line, across in runs],
                      [(q.x(), q.y()) for q in dots]) for cid, (runs, dots) in self.trail.shapes.items()}

    def dragged(self, frame, ids, live, let_go, *more):
        """The ways drawn before a drag, while it is held and once it is let go: live() and let_go() do it, more: values to go through first."""
        self.go(frame)
        self.select(*ids)
        before = self.ways()
        for step in (*more, None):
            live(step)
            self.settle()                                              # (each is worked out: what is kept for the drag stays as it is)
        self.assertTrue(self.win.sync.holds.values)
        self.assertTrue(self.trail.trails.over)
        held = self.ways()
        let_go()
        self.settle()
        self.assertFalse(self.win.sync.holds.values)
        self.assertIsNone(self.trail.trails.over)
        after = self.ways()
        self.win.do_undo()
        self.settle()
        self.assertEqual(self.ways(), before)
        self.assertEqual(held.keys(), after.keys())
        for cid in held:                                               # (point by point, ticks and dots too)
            self.assertEqual(held[cid], after[cid], cid)
        return before, held

    def drag_one(self, frame, cid, group="transform", ids=None, **values):
        pv = self.win.preview
        return self.dragged(frame, ids or (cid,), lambda step: pv.paramsLive.emit(cid, group, values if step is None else step),
                            lambda: pv.paramsCommitted.emit(cid, group, values), {k: v / 2 for k, v in values.items()})

    def drag_moves(self, frame, ids, moves):
        pv = self.win.preview
        return self.dragged(frame, ids, lambda _step: pv.movesLive.emit(moves), lambda: pv.movesCommitted.emit(moves))

    def edit(self, fn):
        self.win.apply("x", fn)
        self.addCleanup(self.win.do_undo)
        self.settle()

    def test_dragged_between_two_keys(self):
        before, held = self.drag_one(45, "a", x=0.9, y=0.3)
        self.assertEqual((len(before["a"][1]), len(held["a"][1])), (2, 3))        # (a key more, at the playhead)
        self.assertEqual(before["a"][0][0][0][:31], [(x, y + 0.3 * H / 2) for x, y in held["a"][0][0][0][:31]])

    def test_dragged_at_a_key(self):
        before, held = self.drag_one(30, "a", x=0.2)
        self.assertEqual((len(before["a"][1]), len(held["a"][1])), (2, 2))
        self.assertEqual(held["a"][1][1][0], W / 2 + 0.2 * W / 2)

    def test_several_dragged(self):
        before, held = self.drag_moves(45, ("a", "b", "still"), {"a": {"x": 0.3, "y": 0.1}, "b": {"x": -0.2, "y": 0.5}})
        self.assertEqual(set(held), {"a", "b"})
        self.assertNotEqual(before["b"], held["b"])

    def test_one_that_rests_dragged_with_one_that_moves(self):
        before, held = self.drag_moves(45, ("a", "still"), {"a": {"x": 0.3, "y": 0.1}, "still": {"x": 0.4, "y": 0.2}})
        self.assertEqual(set(held), {"a"})
        self.assertNotEqual(before["a"], held["a"])
        self.edit(lambda level: edit.find(level, "still")[1]["transform"].update(rotation=keys((0, 0.0), (S, 90.0))))
        self.assertEqual(set(self.drag_moves(45, ("still", "a"), {"a": {"x": 0.3}, "still": {"x": 0.4}})[1]), {"a"})

    def test_only_one_that_rests_dragged_asks_for_nothing(self):
        def more(level):
            for i in range(300):
                level["tracks"].append({"id": f"m{i}", "kind": "video", "name": "v", "clips": [box(f"m{i}", 30 * S, S)]})
        self.edit(more)
        self.go(45)
        self.select("still")
        trail, looked = self.trail, []
        holds = motiontrail._holds
        with mock.patch.object(trail.worker, "submit", side_effect=AssertionError("asked")) as asked, \
                mock.patch.object(motiontrail, "_holds", lambda *a: looked.append(1) or holds(*a)), \
                mock.patch.object(motiontrail, "GoesBy", wraps=motiontrail.GoesBy) as goes_by:
            for i in range(20):
                self.win.preview.paramsLive.emit("still", "transform", {"x": i / 40})
                self.win.preview.repaint()
            self.assertEqual((asked.call_count, goes_by.call_count, trail.shapes), (0, 1, {}))
            self.assertEqual(len(looked), 20)                          # (itself, once a move)
        self.win.cancel_live("preview")

    def test_a_drag_looks_only_at_what_it_touches(self):
        def more(level):
            for i in range(300):
                level["tracks"].append({"id": f"m{i}", "kind": "video", "name": "v", "clips": [box(f"m{i}", 30 * S, S)]})
        self.edit(more)
        self.go(45)
        self.select("a")
        trail, main, seen = self.trail, threading.main_thread(), []
        is_group, has_clips = project.is_group, motiontrail.camera.has_clips
        with mock.patch.object(project, "is_group", lambda c: (threading.current_thread() is trail.worker.runner and seen.append(1)) or is_group(c)), \
                mock.patch.object(motiontrail.camera, "has_clips",
                                  lambda tracks: (threading.current_thread() is trail.worker.runner and seen.append(1000)) or has_clips(tracks)):
            for i in range(5):
                self.win.preview.paramsLive.emit("a", "transform", {"x": i / 10})
                self.settle()
        self.assertLess(sum(seen), 5 * 20)                             # (of 303 clips)
        self.assertIsNot(trail.worker.runner, main)
        self.win.cancel_live("preview")

    def test_a_child_that_rests_on_a_parent_that_turns(self):
        def prep(level):
            tf = edit.find(level, "a")[1]["transform"]
            tf.update(x=0.0, rotation=keys((0, 0.0), (3 * S, 90.0)))
            edit.find(level, "still")[1]["transform"].update(x=0.5)
            parenting.bind(level["tracks"], "still", "a", 0, W, H)
        self.edit(prep)
        before, held = self.drag_one(45, "still", x=0.3)
        self.assertEqual(set(held), {"still"})
        self.assertNotEqual(before["still"], held["still"])

    def test_the_ring_of_a_group_whose_pivot_has_keyframes(self):
        made = []

        def prep(level):
            g = edit.make_group(level, level, ["b", "still"])
            g["transform"].update(pivot_x=keys((0, 0.0), (3 * S, 0.4)), pivot_y=0.0, rotation=keys((0, 0.0), (3 * S, 60.0)))
            made.append(g["id"])
        self.edit(prep)
        self.drag_one(45, made[0], ids=(made[0], "b"), pivot_x=0.3, pivot_y=0.1)

    def test_a_parent_in_a_group_dragged(self):
        def prep(level):
            edit.make_group(level, level, ["a", "still"])
            parenting.bind(level["tracks"], "still", "a", 0, W, H)
        self.edit(prep)
        before, held = self.drag_one(45, "a", ids=("a", "still"), x=0.1, y=-0.4)
        self.assertEqual(set(held), {"a", "still"})
        self.assertNotEqual(before["still"], held["still"])

    def test_the_handles_that_change_the_place_as_well(self):
        """中心點, 錨點, size and turn, of a clip and of a group whose place has keyframes: the way is what it will be when they are let go."""
        made = []

        def prep(level):
            g = edit.make_group(level, level, ["b", "still"])
            g["transform"].update(x=keys((0, 0.0), (3 * S, 0.4)), rotation=keys((0, 0.0), (3 * S, 60.0)), scale=keys((0, 1.0), (3 * S, 0.7)))
            edit.find(level, "a")[1]["transform"].update(rotation=keys((0, 0.0), (3 * S, 60.0)))
            made.append(g["id"])
        self.edit(prep)
        gid, = made
        for what, values in (("pivot", {"pivot_x": 0.3, "pivot_y": 0.1}), ("anchor", {"anchor_x": 0.2, "anchor_y": -0.1, "x": 0.25, "y": 0.05}),
                             ("size", {"scale": 1.4, "x": 0.1, "y": 0.2}), ("turn", {"rotation": 80.0}), ("both", {"rotation": 80.0, "scale": 0.5})):
            for cid, ids in (("a", ("a",)), (gid, (gid, "b"))):
                with self.subTest(what, cid=cid):
                    before, held = self.drag_one(45, cid, ids=ids, **values)
                    if what == "pivot" and cid == gid:                 # (its keyframes go along: there is not one more)
                        self.assertEqual(len(before[gid][1]), len(held[gid][1]))
                        self.assertNotEqual(before[gid], held[gid])

    def test_the_playhead_goes_on_while_it_is_held(self):
        self.go(45)
        self.select("a")
        self.win.preview.paramsLive.emit("a", "transform", {"x": 0.9})
        self.settle()
        held = self.trail.trails
        with mock.patch.object(type(self.win), "settle", lambda win: None):         # (the mouse is still down)
            self.go(70)
        self.assertTrue(self.win.sync.holds.values)
        self.assertIsNot(self.trail.trails, held)
        self.assertEqual(self.trail.trails.keys["a"], [0, S, round(70 / FPS * S - 0.5), 20 * S])
        self.win.cancel_live("preview")

    def test_a_curve_changed_faster_than_it_is_worked_out_goes_along(self):
        self.go(45)
        self.select("a")
        fill, seen = motiontrail.Trails.fill, set()
        with mock.patch.object(motiontrail.Trails, "fill", lambda *a: (time.sleep(0.004), fill(*a))):
            for i in range(40):
                self.win.sync.hold_whole([("a", "transform", "y", keys((0, 0.0), (S, i / 80), (2 * S, 0.0)))], "curves")
                self.win.push_view()
                self.win.show_held()
                self.win.preview.repaint()
                self.wait(0.01)
                seen.add(id(self.trail.shapes["a"]))
        self.win.cancel_live("curves")
        self.settle()
        self.assertGreater(len(seen), 3)

    def test_a_parent_dragged_takes_its_children_along(self):
        self.edit(lambda level: parenting.bind(level["tracks"], "still", "a", 0, W, H))
        before, held = self.drag_one(45, "a", ids=("a", "still"), x=0.1, y=-0.4)
        self.assertEqual(set(held), {"a", "still"})
        self.assertNotEqual(before["still"], held["still"])
        before, held = self.drag_one(45, "still", x=0.4)               # (the child by itself: its parent goes as it went)
        self.assertNotEqual(before["still"], held["still"])

    def test_a_path_dragged_takes_along_what_follows_it(self):
        def prep(level):
            path = edit.find(level, "b")[1]
            path["asset"], _at = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [300, 0, 0, 0, 0, 0]], "closed": False}])
            edit.set_path_follow(level, "a", "b")
            edit.find(level, "a")[1]["transform"].update(x=0.0, path_progress=keys((0, 0.0), (4 * S, 1.0)))
        self.edit(prep)
        before, held = self.drag_one(45, "b", ids=("b", "a"), y=0.8)
        self.assertNotEqual(before["a"], held["a"])
        self.drag_one(45, "a", path_progress=0.9)                      # (slid along it)

    def test_in_a_group_that_is_dragged(self):
        made = []

        def prep(level):
            g = edit.make_group(level, level, ["a", "still"])
            g["transform"].update(x=keys((0, 0.0), (3 * S, 0.4)), rotation=20.0)
            made.append(g["id"])
        self.edit(prep)
        gid, = made
        before, held = self.drag_one(45, gid, ids=(gid, "a"), x=-0.3)
        self.assertEqual(set(held), {gid, "a"})
        self.assertNotEqual(before["a"], held["a"])
        self.drag_one(45, "a", x=0.5)                                  # (and what is in it)

    def test_the_bottom_clip_of_a_group_that_goes_with_it(self):
        def prep(level):
            edit.make_group(level, level, ["a", "b"])["compound"]["anchor"] = True
        self.edit(prep)
        before, held = self.drag_one(45, "a", ids=("a", "b"), x=0.1, y=0.2)
        self.assertNotEqual(before["b"], held["b"])

    def test_what_is_recorded_or_a_parameter_leaves_it_until_let_go(self):
        self.edit(lambda level: edit.find(level, "still")[1].update(expr={"transform.x": "k"}))
        self.win.apply_root("x", lambda root: root.update(rack=[{"id": "r", "name": "k", "value": keys((0, -0.5), (3 * S, 0.5))}]))
        self.addCleanup(self.win.do_undo)
        self.settle()
        self.go(45)
        self.select("a", "still")
        before = self.ways()
        self.assertEqual(set(before), {"a", "still"})
        sync = self.win.sync
        self.addCleanup(self.win.cancel_live, "rack")
        sync.change([(liveedit.RACK, "r", "value", 0.2)], "rack")
        self.win.push_view()
        self.win.show_held()
        self.settle()
        self.assertEqual(self.ways(), before)
        self.win.cancel_live("rack")
        self.settle()
        with mock.patch.object(sync, "recording", True):
            sync.holds.set(("a", "transform", "x"), 0.9, "preview")
            self.win.push_view()
            self.win.show_held()
            self.settle()
            self.assertEqual(self.ways(), before)
        self.win.cancel_live("preview")

    def test_given_up_it_is_as_it_was(self):
        self.go(45)
        self.select("a")
        before = self.ways()
        self.win.preview.paramsLive.emit("a", "transform", {"x": 0.9})
        self.settle()
        self.assertNotEqual(self.ways(), before)
        self.win.cancel_live("preview")
        self.settle()
        self.assertEqual(self.ways(), before)

    def test_what_a_drag_costs_the_interface(self):
        n = 40
        self.go(45)
        self.select("a", "b")
        was, trail, pv = self.trail.trails, self.trail, self.win.preview
        jobs, threads, fill = [], set(), motiontrail.Trails.fill
        interface = threading.main_thread()
        counted = {}

        def count(name, fn):
            def got(*a, **k):
                if threading.current_thread() is interface:
                    counted[name] = counted.get(name, 0) + 1
                return fn(*a, **k)
            return got

        def slow(me, ids, part):
            threads.add(threading.current_thread())
            time.sleep(0.005)
            return fill(me, ids, part)
        work = trail.worker.work
        with mock.patch.object(motiontrail.Trails, "fill", slow), \
                mock.patch.object(trail.worker, "work", lambda *job: (jobs.append(job[0]), work(*job))), \
                mock.patch.object(edit.History, "private_copy", count("copy of the project", edit.History.private_copy)), \
                mock.patch.object(type(self.win), "snapshot", count("snapshot", type(self.win).snapshot)), \
                mock.patch.object(motiontrail, "GoesBy", count("goes_by", motiontrail.GoesBy)), \
                mock.patch.object(motiontrail, "own_piece", count("own_piece", motiontrail.own_piece)), \
                mock.patch.object(motiontrail, "laid_over", count("laid_over", motiontrail.laid_over)), \
                mock.patch.object(trail, "_as_held", count("as held", trail._as_held)), \
                mock.patch.object(motion_trail, "Piece", count("piece", motion_trail.Piece)):
            seen = set()
            for i in range(n):
                pv.paramsLive.emit("a", "transform", {"x": 0.9 - i / 100})
                pv.repaint()
                self.wait(0.01)
                seen.add(id(trail.shapes["a"]))
            self.addCleanup(self.win.cancel_live, "preview")
            during = len(jobs)
            pieces = counted.get("piece", 0)
            self.settle()
        self.assertGreater(len(seen), 3)                               # (it goes along: it does not wait for the mouse to rest)
        self.assertLess(during, n)                                     # (those in between are dropped)
        self.assertLessEqual(pieces, during * 10 + 10)                 # (10 parts are shown: made once for each way that was done, of a alone)
        self.assertNotIn(interface, threads)
        self.assertEqual(counted["copy of the project"], n)            # (the player's own, one a move: none more)
        self.assertEqual(counted["snapshot"], n)
        self.assertEqual((counted["goes_by"], counted["own_piece"]), (1, 1))      # (once a drag, of the one clip)
        self.assertLessEqual(counted["as held"], 2 * n)
        self.assertNotIn("laid_over", counted)
        self.assertEqual(trail.trails.touched, {"a"})
        for key, rows in was.parts.items():                            # (the one that is not dragged is not worked out again)
            if key[0] == "b":
                self.assertIs(trail.trails.parts[key], rows)

    # -- 3D
    def test_seen_through_a_camera_there_is_none(self):
        self.go(45)
        self.select("a")
        self.assertIn("a", self.trail.shapes)
        cam = dict(box("cam", dur=20 * S), camera={"fov": 40.0})
        cam["transform"].update(z=-3.0, x=keys((0, 0.0), (S, 0.5)))
        for name, change in (("the level's", lambda level: level.update(camera={"on": True})),
                             ("switched on by a key", lambda level: level.update(camera={"on": keys((0, False), (S, True))})),
                             ("an object", lambda level: level["tracks"].append({"id": "tc", "kind": "video", "name": "v", "clips": [cam]}))):
            with self.subTest(name):
                self.win.apply("x", change)
                self.settle()
                self.assertEqual(self.trail.shapes, {})
                with_, without = self.bare()
                self.assertEqual(with_, without)
                self.win.preview.paramsLive.emit("a", "transform", {"x": 0.9})    # (nor while it is dragged)
                self.settle()
                self.assertEqual(self.trail.shapes, {})
                self.win.cancel_live("preview")
                self.win.do_undo()                                     # (without it the way is back)
                self.settle()
                self.assertIn("a", self.trail.shapes)

    def test_a_camera_that_is_off_changes_nothing(self):
        self.edit(lambda level: level.update(camera={"on": False}))
        self.go(45)
        self.select("a")
        self.assertIn("a", self.trail.shapes)

    def test_asked_for_once_while_it_is_worked_out(self):
        go_on = threading.Event()
        was, asked = motiontrail.Trails.fill, []
        worker = self.trail.worker
        with mock.patch.object(motiontrail.Trails, "fill", lambda me, ids, n: go_on.wait(20) and was(me, ids, n)), \
                mock.patch.object(worker, "submit", side_effect=lambda *job: (asked.append(job), type(worker).submit(worker, *job))):
            self.win.timeline.set_selection({"a"}, "a")
            for _ in range(5):
                self.win.preview.update()                              # (the interface goes on)
                self.wait()
            self.assertEqual((len(asked), self.trail.shapes), (1, {}))
            go_on.set()
            self.settle()
        self.assertIn("a", self.trail.shapes)

    def test_a_curve_or_an_lfo_being_set_shows_at_once(self):
        """(a dialog's: held as a whole, so the view has all of it)"""
        self.select("still")
        self.win.sync.hold_whole([("still", "clip", "expr", {"transform.x": lfo.make(rate=0.5, amp=0.5)})], "test")
        self.win.push_view()
        self.win.show_held()
        self.settle()
        self.assertIn("still", self.trail.shapes)
        self.win.cancel_live("test")
        self.settle()
        self.assertEqual(self.trail.shapes, {})
        self.win.sync.hold_whole([("still", "transform", "y", keys((0, 0.0), (S, 0.5), (2 * S, 0.0)))], "test")
        self.win.push_view()
        self.win.show_held()
        self.settle()
        line, _across, dots = self.line("still")
        self.assertEqual(dots, [line.at(0), line.at(30), line.at(60)])
        self.win.cancel_live("test")
        self.settle()

    def test_an_error_is_said_and_not_tried_again(self):
        with mock.patch.object(motiontrail.Trails, "place", side_effect=RuntimeError("no")) as place, \
                mock.patch("traceback.print_exception") as said, mock.patch("kiasecut.crashreport.write_exception") as kept:
            self.select("a")
            for f in (40, 41, 100):
                self.go(f)
        self.assertEqual((place.call_count, said.call_count, kept.call_count, self.trail.shapes), (1, 1, 1, {}))

    def test_it_slides_along_as_it_plays(self):
        self.go(300)
        self.select("a")
        trails = self.trail.trails
        first, before = self.trail.shapes_of[2], trails.worked
        self.win.toggle_play()
        self.wait(1.5)
        self.win.toggle_play()
        self.settle()
        moved = self.trail.shapes_of[2] - first
        self.assertEqual(moved, self.win.pos - 300)
        self.assertGreater(moved, 5)
        self.assertIs(self.trail.trails, trails)
        self.assertLessEqual(trails.worked - before, moved + 2 * trails.step)
        self.assertEqual(self.line("a")[0].size(), 181)

    def test_after_an_error_the_way_from_before_does_not_stay(self):
        self.go(45)
        self.select("a")
        self.assertIn("a", self.trail.shapes)
        with mock.patch.object(motiontrail.Trails, "place", side_effect=RuntimeError("no")), mock.patch("traceback.print_exception"):
            self.win.apply("x", lambda level: edit.set_param(level, "a", "transform", "y", 0.25))
            self.addCleanup(self.win.do_undo)
            self.settle()
            self.assertEqual(self.trail.shapes, {})
            with_, without = self.bare()
            self.assertEqual(with_, without)
        self.assertEqual(self.went_wrong, ["RuntimeError('no')"])
        self.went_wrong.clear()

    def bare(self):
        """The preview's picture with and without the hook."""
        pv = self.win.preview
        got = pv.grab().toImage()
        with mock.patch.object(pv, "paint_over", None):
            return got, pv.grab().toImage()

    def test_pixels(self):
        self.go(45)
        for ids, differs in (((), False), (("still",), False), (("a",), True)):
            self.select(*ids)
            with_, without = self.bare()
            self.assertEqual(with_ != without, differs, ids)
        pv = self.win.preview
        self.addCleanup(pv.view_fit)
        size = self.line("a")[1][0].length() / pv._k()
        pv.zoom_to(3.0)
        self.settle()
        self.assertAlmostEqual(self.line("a")[1][0].length() / pv._k(), size, delta=1e-6)       # (a tick is as long on the screen)
        with_, without = self.bare()
        self.assertNotEqual(with_, without)
        for name, value in (("show_guides", False), ("mask_mode", True), ("interactive", False), ("pen", {"edit": None})):
            with mock.patch.object(pv, name, value), mock.patch.object(pv, "paint_pen", lambda *a: None), \
                    mock.patch.object(pv, "update_penbar", None, create=True):
                with_, without = self.bare()
                self.assertEqual(with_, without, name)

    def drawn(self):
        """changed(x, y): whether the way changes the preview's picture at widget point x, y."""
        with_, without = self.bare()
        dpr = with_.devicePixelRatio()
        return lambda x, y: with_.pixel(int(x * dpr), int(y * dpr)) != without.pixel(int(x * dpr), int(y * dpr))

    def along_a_line(self, *more):
        """Clip a goes straight across in its first second, high over the others, and rests there; the preview's points of frames 0 - 24."""
        def prep(level):
            tf = edit.find(level, "a")[1]["transform"]
            tf.update(x=keys((0, -0.8), *more, (S, 0.8)), y=0.7)
        self.win.apply("x", prep)
        self.addCleanup(self.win.do_undo)
        self.settle()
        self.go(60)
        self.select("a")
        pv = self.win.preview
        line, _across, _dots = self.line("a")
        return [pv.canvas_to_widget(line.at(i).x(), line.at(i).y()) for i in range(25)]

    def test_a_tick_at_every_frame_in_the_picture(self):
        at = self.along_a_line()
        changed = self.drawn()
        gap = at[1].x() - at[0].x()
        self.assertGreater(gap, 8)
        for y in (-2, 2):                                              # (2 px off the line: only the ticks reach there)
            row = [changed(x, at[0].y() + y) for x in range(int(at[1].x() - gap / 2), int(at[24].x() + gap / 2))]
            starts = [i for i, on in enumerate(row) if on and (i == 0 or not row[i - 1])]
            self.assertEqual(len(starts), 24)
            for i, start in enumerate(starts):
                self.assertLess(abs(int(at[1].x() - gap / 2) + start + 0.5 - at[i + 1].x()), 1.6)
        self.assertFalse(any(changed(q.x(), q.y() + 5) for q in at[1:]))      # (and no further)

    def test_a_dot_at_every_key_in_the_picture(self):
        at = self.along_a_line((S // 2, 0.0))
        changed = self.drawn()
        dots = [i for i, q in enumerate(at) if all(changed(q.x() + dx, q.y() + dy) for dx in (-1.6, 1.6) for dy in (-1.6, 1.6))]
        self.assertEqual(dots, [0, 15])                                # (a tick is 1 px wide: it does not reach the corners)

    def test_the_preview_paints_itself_when_it_is_worked_out(self):
        go_on, was = threading.Event(), motiontrail.Trails.fill
        painted, paint = [], self.trail.paint
        with mock.patch.object(motiontrail.Trails, "fill", lambda me, ids, n: go_on.wait(20) and was(me, ids, n)), \
                mock.patch.object(self.win.preview, "paint_over", lambda p: (paint(p), painted.append(bool(self.trail.shapes)))):
            self.win.timeline.set_selection({"a"}, "a")
            self.wait(0.5)                                             # (whatever else paints it is over)
            self.assertNotIn(True, painted)
            n = len(painted)
            go_on.set()
            end = time.monotonic() + 10
            while len(painted) == n and time.monotonic() < end:        # (nobody asks it to: no grab, no update)
                self.wait(0.02)
        self.assertEqual(painted[n:n + 1], [True])

    def test_painted_again_nothing_is_made_again(self):
        self.go(300)
        self.select("a", "b")
        pv, trail = self.win.preview, self.trail
        self.addCleanup(pv.view_fit)
        with mock.patch.object(motion_trail, "Piece", wraps=motion_trail.Piece) as piece, \
                mock.patch.object(motion_trail, "shape_of", wraps=motion_trail.shape_of) as shape, \
                mock.patch.object(trail, "_draw", wraps=trail._draw) as draw:
            def count():
                got = piece.call_count, shape.call_count, draw.call_count
                for m in (piece, shape, draw):
                    m.reset_mock()
                return got
            for _ in range(10):
                pv.grab()
            self.assertEqual(count(), (0, 0, 0))
            pv.pan += QPointF(15, 0)                                   # (moved: only its picture)
            pv.grab()
            pv.grab()
            self.assertEqual(count(), (0, 0, 1))
            self.go(301)                                               # (the next frame: the window slides, once)
            self.assertEqual(count()[:2], (0, 2))
            for f in range(302, 317):                                  # (half a second on: the part that comes in, for each of the two,
                self.go(f)                                             #  and the one before it, whose neighbour is there now)
            self.assertLessEqual(count()[0], 2 * 2)
            pv.zoom_to(2.0)                                            # (the ticks are as long on the screen: all of them)
            self.settle()
            pieces, shapes, _drawn = count()
            self.assertGreaterEqual(pieces, 2 * 13)
            self.assertGreaterEqual(shapes, 2)
            pv.grab()
            self.assertEqual(count(), (0, 0, 0))

    def test_the_picture_is_of_the_way_there_is_now(self):
        self.go(300)
        self.select("a")
        pv, trail = self.win.preview, self.trail
        for change in (lambda: self.go(330), lambda: self.win.apply("x", lambda level: edit.set_param(level, "a", "transform", "y", 0.25))):
            before = trail.picture
            change()
            self.settle()
            img, at = trail.picture
            now, there = trail._draw([trail.shapes["a"]], pv.canvas_rect(), pv.devicePixelRatioF())
            self.assertEqual((img, at), (now, there))
            self.assertNotEqual((img, at), before)
        self.win.do_undo()

    def test_the_ticks_where_two_parts_meet(self):
        self.win.apply("x", lambda level: edit.find(level, "a")[1]["transform"].update(y=EASED))
        self.addCleanup(self.win.do_undo)
        self.go(20)
        self.select("a")
        trails = self.trail.trails
        whole = motion_trail.Piece(0, trails.points("a", 0, 110), None, None, (), self.win.preview._k())
        across = self.line("a")[1]
        self.assertEqual(across[:31], whole.across[:31])

    def test_a_screen_of_two_px_to_one(self):
        self.go(45)
        self.select("a")
        pv = self.win.preview
        one, two = (self.trail._draw([self.trail.shapes["a"]], pv.canvas_rect(), dpr) for dpr in (1.0, 2.0))
        self.assertEqual(two[0].devicePixelRatio(), 2.0)
        size = two[0].deviceIndependentSize()
        self.assertLess(abs(size.width() - one[0].width()) + abs(size.height() - one[0].height()), 4)
        self.assertLess((two[1] - one[1]).manhattanLength(), 1.01)

    def test_what_is_off_the_canvas_is_drawn(self):
        self.win.apply("x", lambda level: edit.find(level, "a")[1]["transform"].update(x=keys((0, -3.0), (S, 0.0))))
        self.addCleanup(self.win.do_undo)
        self.go(15)
        self.select("a")
        line, _a, _d = self.line("a")
        self.assertLess(line.at(0).x(), -W / 2)
        pv = self.win.preview
        self.addCleanup(pv.view_fit)
        pv.zoom_to(0.3)
        self.settle()
        q = pv.canvas_to_widget(line.at(10).x(), line.at(10).y())
        self.assertLess(q.x(), pv.canvas_rect().left())
        self.assertGreater(q.x(), 0)
        with_, without = self.bare()
        dpr = with_.devicePixelRatio()
        at = [(round((q.x() + dx) * dpr), round((q.y() + dy) * dpr)) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
        self.assertTrue(any(with_.pixel(*xy) != without.pixel(*xy) for xy in at))

    def test_obs_does_not_get_it(self):
        from kiaselive import follow
        self.go(45)
        self.select("a")
        self.assertIn("a", self.trail.shapes)
        pv = self.win.preview
        got = follow.record(pv)
        self.assertIsNotNone(got)
        with mock.patch.object(pv, "paint_over", None):
            self.assertEqual(got, follow.record(pv))
        said = {"level": "x", "canvas": [W, H], "picture": base64.b64encode(got).decode()}
        out = bytearray(W * H * 4)
        follow.Editing(said).draw(out, W, H, 0, 0, W, H)
        a = np.frombuffer(out, np.uint8).reshape(H, W, 4)[..., 3].copy()
        x, y = (round(v) for v in self.line("a")[0].at(5).toTuple())     # (far from its frame, now at the right)
        self.assertFalse(a[y - 6:y + 7, x - 6:x + 7].any())

    def test_no_picture_or_export_has_it(self):
        self.go(45)
        v = self.win.snapshot()
        v["selected"] = []
        plain = render.Renderer(None).render(v, 45, W, H)
        shown = self.win.preview.image()
        self.select("a")
        self.assertIn("a", self.trail.shapes)
        self.assertEqual(self.win.preview.image(), shown)
        v = self.win.snapshot()
        self.assertEqual(render.Renderer(None).render(v, 45, W, H), plain)


class Jobs(unittest.TestCase):
    """What the scopes and this share (ui/newestjob.py)."""

    def test_only_the_newest_waits_and_it_is_busy_until_done(self):
        from kiasecut.ui import newestjob
        begun, go_on, did = threading.Event(), threading.Event(), []

        class Job(newestjob.NewestJob):
            def work(self, n):
                did.append(n)
                begun.set()
                go_on.wait(20)
        with mock.patch.object(newestjob, "IDLE_S", 0.05):
            job = Job()
            self.assertTrue(job.idle())
            job.submit(1)
            self.assertTrue(begun.wait(20))
            self.assertFalse(job.idle())
            for n in (2, 3, 4):
                job.submit(n)
            thread = job.runner
            go_on.set()
            thread.join(20)
            self.assertFalse(thread.is_alive())                        # (nothing to do: it ends)
            self.assertEqual((did, job.idle(), job.runner), ([1, 4], True, None))
            job.submit(5)
            end = time.monotonic() + 20
            while len(did) < 3 and time.monotonic() < end:
                time.sleep(0.005)
            self.assertEqual(did, [1, 4, 5])


class Elsewhere(unittest.TestCase):
    def test_a_preview_of_another_program_has_none(self):
        from kiasecut.ui.preview import Preview
        pv = Preview()
        self.addCleanup(pv.deleteLater)
        self.assertIsNone(pv.paint_over)
        import ast
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for folder in ("kiasedesign",):
            for name in os.listdir(os.path.join(root, folder)):
                if name.endswith(".py"):
                    with open(os.path.join(root, folder, name), encoding="utf-8") as f:
                        names = {n.attr if isinstance(n, ast.Attribute) else getattr(n, "module", None) for n in ast.walk(ast.parse(f.read()))}
                    self.assertFalse({"motion_trail", "MotionTrail"} & names, name)


if __name__ == "__main__":
    unittest.main()
