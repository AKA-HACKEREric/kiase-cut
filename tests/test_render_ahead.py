"""The live renderer's work ahead of and around the drawing (a view that is never written into, view["shared_copy"]): pictures
decoded before their frame on other threads (render.Ahead, Renderer.look_ahead), the clips of a track found by frame number
(Renderer.frame_clips), uniforms sent only when they change (glrender.GL.put) - the picture is the same, pixel for pixel."""
import os
import random
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter  # noqa: E402

from kiasecut import glrender, project, render  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000
W, H = 320, 180

try:
    glrender.GL().ctx.release()
    HAVE_GL = True
except Exception:                                    # no OpenGL 3.3 / moderngl here
    HAVE_GL = False


def pixels(img):
    im = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(bytes(im.constBits()), np.uint8).reshape(im.height(), im.width(), 4).astype(int)


def clip(cid, path, start, dur, **tf):
    t = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
    t.update(tf)
    return {"id": cid, "type": "image", "name": cid, "start_us": start, "duration_us": dur, "source_start_us": 0,
            "media": {"path": path, "width": 400, "height": 300}, "transform": t}


class Pictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.pics = []
        for i in range(24):                               # (a picture sequence: a file for each frame; one a JPEG)
            im = QImage(400, 300, QImage.Format_ARGB32)
            im.fill(Qt.transparent)
            p = QPainter(im)
            g = QLinearGradient(0, 0, 400, 300)
            g.setColorAt(0, QColor.fromHsv(i * 15, 200, 250, 255))
            g.setColorAt(1, QColor.fromHsv((i * 15 + 120) % 360, 120, 200, 90))
            p.fillRect(20 + i * 3, 10, 300, 260, g)
            p.end()
            path = os.path.join(cls.dir, f"s{i:02d}." + ("jpg" if i == 5 else "png"))
            im.save(path)
            cls.pics.append(path)

    def wait(self, ahead, path):
        for _ in range(2000):
            with ahead.cv:
                if ahead.jobs[path][0] == "done":
                    return
            time.sleep(0.005)
        self.fail("not decoded")

    def test_a_picture_decoded_ahead_is_the_one_decoded_in_place(self):
        ahead = render.Ahead()
        try:
            for path in (self.pics[0], self.pics[5]):
                for w, h in ((400, 300), (150, 100), (60, 60)):
                    ahead.want(path, w, h, 3)
                    self.wait(ahead, path)
                    got = ahead.take(path, w, h)
                    self.assertIsNotNone(got)
                    here = render.Mips(path)
                    there = here.at(w, h)
                    self.assertEqual(sorted(got.levels), sorted(here.levels))
                    self.assertTrue((pixels(got.at(w, h)) == pixels(there)).all())
                    self.assertIsNone(ahead.take(path, w, h))                # (taken once)
        finally:
            ahead.close()

    def test_one_decoded_for_another_size_is_not_used(self):
        ahead = render.Ahead()
        try:
            ahead.want(self.pics[1], 60, 60, 0)
            self.wait(ahead, self.pics[1])
            self.assertIsNone(ahead.take(self.pics[1], 400, 300))
            self.assertEqual(ahead.bytes, 0)
        finally:
            ahead.close()

    def test_what_nobody_wants_any_more_goes(self):
        ahead = render.Ahead()
        try:
            ahead.want(self.pics[2], 400, 300, 0)
            self.wait(ahead, self.pics[2])
            self.assertGreater(ahead.bytes, 0)
            for _ in range(render.AHEAD_LEFT_FRAMES + 2):
                ahead.tick()
            self.assertEqual((ahead.jobs, ahead.bytes, ahead.skip), ({}, 0, set()))
            ahead.want(self.pics[3], 400, 300, 0)                            # (its clip shows on and on, and never draws it)
            self.wait(ahead, self.pics[3])
            for _ in range(render.AHEAD_KEPT_FRAMES + 2):
                ahead.tick()
                ahead.want(self.pics[3], 400, 300, 0)
            self.assertEqual((ahead.jobs, ahead.bytes, ahead.skip), ({}, 0, {self.pics[3]}))
        finally:
            ahead.close()

    def test_pictures_far_ahead_are_begun_only_when_many_begin_together(self):
        ahead = render.Ahead()
        try:
            for path in self.pics[:3]:                       # three, three seconds off: not yet
                ahead.want(path, 400, 300, 180, far=True)
            time.sleep(0.3)
            ahead.tick()
            time.sleep(0.2)
            with ahead.cv:
                self.assertEqual({j[0] for j in ahead.jobs.values()}, {"wait"})
            for i, path in enumerate(self.pics[3:3 + render.AHEAD_MANY]):      # a part that opens with many: begun now
                ahead.want(path, 400, 300, 120 + i % 2, far=True)
            for path in self.pics[3:3 + render.AHEAD_MANY]:
                self.wait(ahead, path)
            with ahead.cv:
                self.assertEqual({ahead.jobs[q][0] for q in self.pics[:3]}, {"wait"})
            ahead.want(self.pics[0], 400, 300, 50)           # (within what is decoded ahead anyway)
            ahead.tick()                                     # (the next frame: those waiting look again)
            self.wait(ahead, self.pics[0])
        finally:
            ahead.close()

    def sequence(self):
        p = project.new(W, H, 30.0)
        step = S // 30
        seq = [clip(f"q{i}", self.pics[i], round(i * 2 * step), round(2 * step), scale=0.8) for i in range(24)]
        grow = clip("grow", self.pics[7], S // 2, S, x=0.4, scale={"keys": [[0, 0.0, 0, 0, 0, 0], [S, 1.5, 0, 0, 0, 0]]})
        still = clip("zero", self.pics[9], 0, 2 * S, scale=0.0)             # (shows all along and draws nothing)
        p["tracks"] = [{"id": "t0", "kind": "video", "name": "", "clips": seq},
                       {"id": "t1", "kind": "video", "name": "", "clips": [grow]},
                       {"id": "t2", "kind": "video", "name": "", "clips": [still]}]
        project.refresh_duration(p)
        project.link(p)
        return p

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_a_sequence_drawn_with_its_pictures_decoded_ahead_is_the_same(self):
        frames = list(range(0, 50))

        def draw(view, ahead):
            was, glrender.AHEAD = glrender.AHEAD, ahead
            r = glrender.make(lambda *a: None)
            try:
                out = []
                for f in frames:
                    out.append(pixels(r.render(view, f, W, H)))
                    time.sleep(0.004)                        # (as a preview playing: the other threads get their turn)
                held = sum(sum(x.sizeInBytes() for x in v.levels.values()) if isinstance(v, render.Mips) else v.sizeInBytes()
                           for v in r.images.values())
                self.assertEqual(r.images_bytes[0], held)      # (the running total of the pictures kept is their sum)
                return out, list(r.errors), r.ahead
            finally:
                glrender.AHEAD = was
                r.close()
        p = self.sequence()
        a, ea, _none = draw(p, True)                          # (not marked shared_copy: nothing is decoded ahead)
        self.assertIsNone(_none)
        b, eb, used = draw(dict(p, shared_copy=True), True)
        c, ec, unused = draw(dict(p, shared_copy=True), False)
        self.assertEqual((ea, eb, ec), ([], [], []))
        self.assertIsNotNone(used)
        self.assertIsNone(unused)
        self.assertTrue(all(x.any() for x in a))
        for i, (x, y, z) in enumerate(zip(a, b, c)):
            self.assertTrue((x == y).all() and (x == z).all(), f"frame {frames[i]}")
        self.assertNotIn(self.pics[9], used.jobs)             # (the clip of no size: its picture was never asked for)


class Levels(unittest.TestCase):
    """A big picture's levels: one that has to be decoded from the file again is stood in for by the level there is while a
    preview plays (Renderer.hurry) and is the picture itself in any other frame; the levels not drawn lately are dropped
    before whole pictures (Renderer.fit_images)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QColorSpace
        cls.dir = tempfile.mkdtemp()
        cls.big = []
        for i, space in enumerate((None, QColorSpace.DisplayP3, None, None)):
            im = QImage(2400, 1800, QImage.Format_ARGB32 if i != 2 else QImage.Format_RGB32)
            im.fill(Qt.transparent if i != 2 else Qt.darkGray)
            p = QPainter(im)
            g = QLinearGradient(0, 0, 2400, 1800)
            g.setColorAt(0, QColor.fromHsv(i * 80, 220, 250, 255))
            g.setColorAt(0.5, QColor.fromHsv(i * 80 + 60, 90, 120, 40))
            g.setColorAt(1, QColor.fromHsv((i * 80 + 150) % 360, 160, 230, 200))
            p.fillRect(100, 60 + 40 * i, 2200, 1500, g)
            p.end()
            if space is not None:
                im.setColorSpace(QColorSpace(space))
            path = os.path.join(cls.dir, f"big{i}.png")
            im.save(path)
            cls.big.append(path)

    def wait(self, ahead, path):
        Pictures.wait(self, ahead, path)

    def next_frame(self, r):
        r.images_before, r.images_now = r.images_now, set()
        r.images_frame += 1
        r.stood_in = False

    def test_a_playing_frame_draws_the_level_there_is_until_the_bigger_one_is_decoded(self):
        for path in self.big[:2]:
            r = render.Renderer()
            try:
                small = r.image(path, 500, 375)
                self.assertEqual(sorted(r.images[path].levels), [2])            # (the whole of it was not kept beside it)
                self.next_frame(r)
                r.hurry = True
                self.assertTrue(r.image(path, 2000, 1500) is small or r.image(path, 2000, 1500) == small)
                self.assertTrue(r.stood_in)
                self.wait(r.ahead, path)
                self.next_frame(r)
                got = r.image(path, 2000, 1500)
                self.assertFalse(r.stood_in)
                here = render.Mips(path)
                self.assertTrue(got == here.at(2000, 1500))
                self.assertEqual(sorted(r.images[path].levels), [0, 2])
                self.assertEqual(r.images_bytes[0], sum(x.sizeInBytes() for x in r.images[path].levels.values()))
                self.assertTrue(r.image(path, 1100, 800) == here.at(1100, 800))          # (made from the whole it has now)
                self.assertFalse(r.stood_in)
            finally:
                r.close()

    def test_a_picture_drawn_at_two_sizes_gets_the_bigger_level(self):
        path = self.big[0]
        r = render.Renderer()
        try:
            r.image(path, 250, 180)
            r.hurry = True
            for _ in range(400):                         # (frames of a preview playing: one clip shows it big, one smaller)
                self.next_frame(r)
                big = r.image(path, 2000, 1500)
                soft = r.stood_in
                mid = r.image(path, 1100, 800)
                if not r.stood_in:
                    break
                self.assertTrue(soft)
                time.sleep(0.005)
            here = render.Mips(path)
            self.assertTrue(big == here.at(2000, 1500) and mid == here.at(1100, 800))
            self.assertEqual(r.ahead.jobs, {})
        finally:
            r.close()

    def test_one_decoded_ahead_for_a_bigger_size_is_made_smaller_not_decoded_again(self):
        path = self.big[0]
        r = render.Renderer()
        try:
            r.ahead = render.Ahead()
            r.ahead.want(path, 1100, 800, 0)                 # (thought to begin at this size)
            self.wait(r.ahead, path)
            made, whole = [], render.Mips._make

            def counted(mips, n):
                made.append((sorted(mips.levels), n))
                return whole(mips, n)
            render.Mips._make = counted
            try:
                got = r.image(path, 500, 375)                # (and drawn smaller)
            finally:
                render.Mips._make = whole
            self.assertEqual(made, [([1], 2)])               # (from the level it had: the file was not read again)
            self.assertTrue(got == render.Mips(path).at(500, 375))
            self.assertFalse(r.stood_in)
            self.assertEqual(r.ahead.jobs, {})
        finally:
            r.close()

    def test_the_coverage_picture_is_the_two_alphas_and_their_product(self):
        rnd = np.random.default_rng(3)
        for w, h in ((1, 1), (7, 5), (301, 200), (1100, 700)):
            a, b = (QImage(w, h, QImage.Format_ARGB32_Premultiplied) for _ in range(2))
            want = np.zeros((h, w, 4), int)
            want[..., 3] = 255
            for i, im in enumerate((a, b)):
                im.fill(Qt.transparent)
                alpha = rnd.integers(0, 256, (h, w), dtype=np.uint8)
                alpha[:, : w // 3] = 0 if i else 255
                px = np.frombuffer(im.bits(), np.uint8).reshape(h, im.bytesPerLine() // 4, 4)
                px[:, :w] = alpha[..., None]                 # (white, premultiplied)
                want[..., i] = alpha
            for parts in ((a, b), (a, None), (None, b)):
                exp = want.copy()
                for i, part in enumerate(parts):
                    if part is None:
                        exp[..., i] = 0
                exp[..., 2] = (exp[..., 0] * exp[..., 1] + 127) // 255
                got = render.coverage_picture(*parts)
                self.assertEqual(got.format(), QImage.Format_RGBA8888)
                self.assertTrue((pixels(got) == exp).all(), f"{w} x {h}")

    def test_a_frame_that_is_not_played_waits_for_the_level(self):
        path = self.big[0]
        r = render.Renderer()
        try:
            r.image(path, 500, 375)
            self.next_frame(r)
            got = r.image(path, 2000, 1500)
            self.assertFalse(r.stood_in)
            self.assertIsNone(r.ahead)
            self.assertTrue(got == render.Mips(path).at(2000, 1500))
            r.hurry = True                               # (one being decoded for a played frame is taken, not decoded twice)
            r.image(self.big[1], 500, 375)
            self.next_frame(r)
            r.image(self.big[1], 2000, 1500)
            self.assertTrue(r.stood_in)
            r.hurry = False
            self.next_frame(r)
            got = r.image(self.big[1], 2000, 1500)
            self.assertFalse(r.stood_in)
            self.assertTrue(got == render.Mips(self.big[1]).at(2000, 1500))
            self.assertEqual(r.ahead.jobs, {})
        finally:
            r.close()

    def test_levels_not_drawn_lately_go_before_pictures(self):
        a, b, c = self.big[0], self.big[2], self.big[3]
        whole, half = 2400 * 1800 * 4, 1200 * 900 * 4
        was = render.IMAGE_CACHE_BYTES
        render.IMAGE_CACHE_BYTES = whole + 5 * half // 2     # (a's whole, a level of it and of b: no room for one more)
        r = render.Renderer()
        try:
            r.image(a, 2000, 1500)                           # zoomed into for a frame
            for _ in range(3):
                self.next_frame(r)
                r.image(b, 1100, 800)
                r.image(a, 1100, 800)
            self.assertEqual(sorted(r.images[a].levels), [0, 1])
            self.next_frame(r)
            r.image(c, 1100, 800)                            # one more picture: over the budget
            r.image(b, 1100, 800)
            r.image(a, 1100, 800)
            self.assertEqual(list(r.images), [c, b, a])
            self.assertEqual(sorted(r.images[a].levels), [1])
            self.assertEqual(r.images_bytes[0], 3 * half)
            self.assertEqual(r.images_bytes[0], sum(m.bytes for m in r.images.values()))
        finally:
            render.IMAGE_CACHE_BYTES = was
            r.close()

    def test_the_pictures_of_the_frame_before_are_dropped_last(self):
        a, b, c, d = self.big
        half = 1200 * 900 * 4
        was = render.IMAGE_CACHE_BYTES
        render.IMAGE_CACHE_BYTES = round(2.5 * half)
        r = render.Renderer()
        try:
            r.image(a, 1100, 800)
            r.image(b, 1100, 800)
            self.next_frame(r)
            r.image(c, 1100, 800)                            # (3 of them: over, but not IMAGES_OVER times over)
            self.assertEqual(list(r.images), [a, b, c])
            r.image(d, 1100, 800)                            # (4: too many - the one longest undrawn goes)
            self.assertEqual(list(r.images), [b, c, d])
            self.next_frame(r)
            self.next_frame(r)
            r.image(a, 1100, 800)                            # (none of them drawn for two frames: down to the budget)
            self.assertEqual(list(r.images), [d, a])
            self.assertEqual(r.images_bytes[0], 2 * half)
        finally:
            render.IMAGE_CACHE_BYTES = was
            r.close()


class FrameClips(unittest.TestCase):
    def test_the_clips_of_a_frame_are_those_looked_through_one_by_one(self):
        rnd = random.Random(7)
        r = render.Renderer()
        for fps in (30.0, 60.0, 23.976):
            for n in (1, 5, 40, 300):
                clips, t = [], 0
                for i in range(n):                            # (in order, some touching, some with a gap, some a frame long)
                    t += rnd.choice((0, 0, 1, 16666, 33333, 250000))
                    d = rnd.choice((1, 16666, 16667, 33333, 100000, 1_000_000))
                    clips.append({"id": str(i), "start_us": t, "duration_us": d})
                    t += d
                for f in range(0, int(t * fps / S) + 3):
                    for t_us in (f / fps * S, f / fps * S + 5000):
                        self.assertEqual(list(r.frame_clips(clips, t_us, fps)), [c for c in clips if render.on_frame(c, t_us, fps)])
        mixed = [{"id": "a", "start_us": 2 * S, "duration_us": S}, {"id": "b", "start_us": 0, "duration_us": 5 * S}]   # (out of order)
        for f in range(0, 200):
            self.assertEqual(list(r.frame_clips(mixed, f / 30.0 * S, 30.0)), [c for c in mixed if render.on_frame(c, f / 30.0 * S, 30.0)])


@unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
class Mattes(unittest.TestCase):
    """Clips cut by the same compound at the same moment and size: its picture is drawn once for the frame (GLRenderer._gl_matte)."""
    setUpClass = classmethod(Pictures.setUpClass.__func__)     # (the same picture files)

    def masked(self):
        from kiasecut import edit
        p = project.new(W, H, 30.0)
        a, b, c, d = self.pics[:4]
        mover = clip("m1", c, 0, 2 * S, scale=0.5)
        mover["transform"]["x"] = {"keys": [[0, -0.6, 0, 0, 0, 0], [2 * S, 0.6, 0, 0, 0, 0]]}
        p["tracks"] = [
            {"id": "t0", "kind": "video", "name": "", "clips": [clip("bg", a, 0, 2 * S, scale=1.3)]},
            {"id": "t1", "kind": "video", "name": "", "clips": [clip("x1", b, 0, 2 * S, x=-0.3)]},
            {"id": "t2", "kind": "video", "name": "", "clips": [clip("x2", d, 0, 2 * S, x=0.3, opacity=0.8)]},
            {"id": "t3", "kind": "video", "name": "", "clips": [clip("x3", b, 0, 2 * S, y=0.4, scale=0.5)]},     # (smaller: another size of the mask)
            {"id": "t4", "kind": "video", "name": "", "clips": [clip("late", d, S // 2, S, y=-0.4)]},            # (began later: another moment of it)
            {"id": "t5", "kind": "video", "name": "", "clips": [mover]},
            {"id": "t6", "kind": "video", "name": "", "clips": [clip("m2", a, 0, 2 * S, x=0.2, y=0.2, scale=0.3, rotation=30.0)]},
        ]
        project.refresh_duration(p)
        project.link(p)
        edit.make_compound(p, p, ["m1", "m2"])
        comp = next(k for t in p["tracks"] for k in t["clips"] if k.get("compound_id"))
        comp["transform"]["opacity"] = 0.0                    # (only its use as a mask shows)
        for cid in ("x1", "x2", "x3", "late"):
            edit.set_mask(p, cid, "compound")
            edit.set_mask_compound(p, cid, comp["compound_id"], p["compounds"][comp["compound_id"]])
        return project.link(p)

    def test_a_mask_compound_shared_by_clips_is_drawn_once_and_the_frame_is_the_same(self):
        frames = (0, 9, 15, 16, 29, 44, 59)

        def draw(view):
            r = glrender.make(lambda *a: None)
            drawn, whole = [0], r.gl_tracks

            def counted(tgt, base, tracks, *a, **k):
                drawn[0] += 1
                return whole(tgt, base, tracks, *a, **k)
            r.gl_tracks = counted
            try:
                out = [pixels(r.render(view, f, W, H)) for f in frames]
                return out, list(r.errors), drawn[0], (r.frame_mattes, r.frame_matte_bytes)
            finally:
                r.close()
        p = self.masked()
        a, ea, na, _left = draw(p)
        b, eb, nb, left = draw(dict(p, shared_copy=True))
        self.assertEqual((ea, eb), ([], []))
        self.assertEqual(left, ({}, 0))                       # (nothing kept past the frame)
        self.assertLess(nb, na)                               # (x1 and x2 share one picture of the mask)
        for i, (x, y) in enumerate(zip(a, b)):
            self.assertTrue(x.any())
            self.assertTrue((x == y).all(), f"frame {frames[i]}")


@unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
class Ink(unittest.TestCase):
    """A group on a layer of its own (it has a mask) with something small in it: only the part of the layer that was drawn
    on is drawn down, and an effect that works one px at a time (@pixelwise) only works there (GL.draw's ink,
    GLRenderer.inked_content) - the frame is the same, pixel for pixel."""
    setUpClass = classmethod(Pictures.setUpClass.__func__)     # (the same picture files)

    def tiles(self):
        from kiasecut import edit
        p = project.new(W, H, 30.0)
        a, b, c, d = self.pics[:4]
        tracks = [{"id": "t0", "kind": "video", "name": "", "clips": [clip("bg", a, 0, 2 * S, scale=1.3)]}]
        spots = [("g0", -0.6, -0.5, {}), ("g1", -0.2, -0.5, {"rotation": 20.0}), ("g2", 0.2, -0.5, {"opacity": 0.6}),
                 ("g3", 0.6, -0.5, {}), ("g4", -0.6, 0.4, {}), ("g5", -0.2, 0.4, {}), ("g6", 0.2, 0.4, {}), ("g7", 0.6, 0.4, {}),
                 ("g8", 3.0, 3.0, {}), ("g9", 0.95, 0.0, {})]                # (g8: off the picture; g9: half off it)
        for i, (cid, x, y, tf) in enumerate(spots):
            one = clip(cid, (b, c, d)[i % 3], 0, 2 * S, x=x, y=y, scale=0.22, **tf)
            if i == 4:
                one["transform"]["x"] = {"keys": [[0, -0.9, 0, 0, 0, 0], [2 * S, 0.9, 0, 0, 0, 0]]}
            tracks.append({"id": f"t{i + 1}", "kind": "video", "name": "", "clips": [one]})
        tracks.append({"id": "tm", "kind": "video", "name": "", "clips": [clip("m1", c, 0, 2 * S, scale=0.9, rotation=10.0)]})
        p["tracks"] = tracks
        project.refresh_duration(p)
        edit.add_effect(p, "g1", "builtin:channel_multiply")["params"].update(IN_R=40.0, IN_A=0.8)
        edit.add_effect(p, "g3", "builtin:channel_multiply")["params"]["IN_G"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [2 * S, 100.0, 0, 0, 0, 0]]}
        edit.add_effect(p, "g5", "builtin:blur")                              # (reads around: the whole layer, as before)
        edit.add_effect(p, "g6", "builtin:channel_multiply")["params"]["IN_B"] = 10.0
        edit.add_effect(p, "g6", "builtin:blur")
        edit.add_effect(p, "g8", "builtin:channel_multiply")
        edit.add_effect(p, "g9", "builtin:channel_multiply")["params"]["IN_R"] = 20.0
        edit.make_compound(p, p, ["m1"])
        comp = next(k for t in p["tracks"] for k in t["clips"] if k.get("compound_id"))
        comp["transform"]["opacity"] = 0.0                    # (only its use as a mask shows)
        groups = []
        for cid, *_ in spots:
            g = edit.make_group(p, p, [cid] if cid != "g7" else ["g7"])
            groups.append(g)
        for i, g in enumerate(groups):
            mask = {"enabled": True, "invert": i % 2 == 1, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0, "feather": 0.0}
            if i in (2, 7):                                   # a mask of its own shape, soft
                g["mask"] = dict(mask, kind="ellipse", feather=0.2, w=0.5, h=0.6)
            else:
                g["mask"] = dict(mask, kind="compound", compound_id=comp["compound_id"], matte="alpha", t_off=0)
        groups[5]["transform"].update(scale=1.2, rotation=-8.0)
        groups[0]["transform"]["x"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [2 * S, 0.3, 0, 0, 0, 0]]}
        return project.link(p), groups

    def test_a_group_layer_drawn_down_only_where_it_was_drawn_on_is_the_same_frame(self):
        frames = (0, 7, 15, 31, 44, 59)

        def draw(view, ink):
            was, glrender.INK = glrender.INK, ink
            r = glrender.make(lambda *a: None)
            parts, whole = [0, 0], glrender.GL.draw

            def counted(gl, tgt, tex, straight, rect, world, *a, **k):
                parts[0 if len(a) > 7 and a[7] is not None or k.get("part") is not None else 1] += 1
                return whole(gl, tgt, tex, straight, rect, world, *a, **k)
            glrender.GL.draw = counted
            try:
                return [pixels(r.render(view, f, W, H)) for f in frames], list(r.errors), parts
            finally:
                glrender.GL.draw = whole
                glrender.INK = was
                r.close()
        p, groups = self.tiles()
        self.assertTrue(all(g.get("mask") for g in groups))
        for view in (p, dict(p, shared_copy=True)):
            a, ea, na = draw(view, False)
            b, eb, nb = draw(view, True)
            self.assertEqual((ea, eb), ([], []))
            self.assertEqual(na[0], 0)
            self.assertGreater(nb[0], 6 * len(frames))        # (most of the groups were drawn down by part)
            for i, (x, y) in enumerate(zip(a, b)):
                self.assertTrue(x.any())
                self.assertTrue((x == y).all(), f"frame {frames[i]}: {int((x != y).any(axis=2).sum())} px differ, by up to {int(abs(x - y).max())}")

    def test_every_pixelwise_filter_is_one(self):
        """A filter marked @pixelwise: nothing stays nothing, and a px of the result does not change when the others do."""
        from kiasecut import fx
        rnd = np.random.default_rng(7)
        names = [ref for ref in fx.builtin_refs() if fx.get(ref).pixelwise]
        self.assertIn("builtin:channel_multiply", names)
        eng = glrender.GL()
        try:
            for ref in names:
                d = fx.get(ref)
                self.assertEqual(d.passes, 1)
                vals = {q.name: fx.uniform_value(q, None, 0) for q in d.params}

                def run(arr):
                    tex = eng.ctx.texture((64, 48), 4, np.ascontiguousarray(arr).tobytes())
                    try:
                        out = eng.fx.run_tex(d, vals, tex, 64, 48)
                        return np.frombuffer(out.read(), np.uint8).reshape(48, 64, 4).astype(int)
                    finally:
                        tex.release()
                self.assertFalse(run(np.zeros((48, 64, 4), np.uint8)).any(), ref)
                a = rnd.integers(0, 256, (48, 64, 4), dtype=np.uint8)
                a[..., :3] = (a[..., :3].astype(int) * a[..., 3:] // 255).astype(np.uint8)        # (premultiplied)
                b = a.copy()
                b[:, 32:] = 0
                b[:10] = 255
                x, y = run(a), run(b)
                self.assertTrue((x[10:, :32] == y[10:, :32]).all(), ref)
        finally:
            eng.ctx.release()


class ManyPictures(unittest.TestCase):
    """More pictures in one frame than there is room for: each is decoded and sent to the card once, not every frame, what is kept
    has an end, and the frame is the same as with room for all."""
    ONE = 200 * 150 * 4                                  # (what a picture of 200 x 150 holds)

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.pics = []
        for i in range(8):
            im = QImage(200, 150, QImage.Format_RGB32)
            im.fill(QColor.fromHsv(i * 40, 220, 220))
            cls.pics.append(os.path.join(cls.dir.name, f"m{i}.png"))
            im.save(cls.pics[-1])

    def setUp(self):
        real, self.decoded = render.Mips._make, []

        def made(mips, n):
            self.decoded.append(mips.path)
            return real(mips, n)
        self.patch(render.Mips, "_make", made)

    def patch(self, what, name, value, create=False):
        p = mock.patch.object(what, name, value, create=create)
        p.start()
        self.addCleanup(p.stop)

    def project(self, pics=None):
        proj = project.new(W, H, 30.0)
        proj["tracks"] = [{"id": f"t{i}", "name": "", "kind": "video", "clips": [
            clip(f"c{i}", path, 0, 2 * S, scale=0.5, x=i / 5 - 0.7, y=(i % 3) / 3 - 0.3)]} for i, path in enumerate(pics or self.pics)]
        return proj

    def frames(self, r, n=4, proj=None):
        proj = proj or self.project()
        return [pixels(r.render(proj, i, W, H)) for i in range(n)]

    def no_room(self):
        self.patch(render, "IMAGE_CACHE_BYTES", 2 * self.ONE)
        self.patch(glrender, "TEX_CACHE_BYTES", 2 * self.ONE)

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_each_is_decoded_and_sent_once(self):
        r = glrender.GLRenderer()
        self.addCleanup(r.close)
        want = self.frames(r)
        self.no_room()
        r = glrender.GLRenderer()
        self.addCleanup(r.close)
        self.decoded.clear()
        got = self.frames(r)
        self.assertEqual(sorted(self.decoded), self.pics)
        self.assertEqual(len(r.gl.textures), 8)                      # (they were sent anew when decoded anew, and the old ones stayed)
        self.assertLessEqual(r.images_bytes[0], 3 * self.ONE)        # (IMAGES_OVER times two: the card has them, they are not all kept twice)
        for a, b in zip(got, want):
            self.assertTrue((a == b).all())

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_what_the_card_keeps_has_an_end(self):
        r = glrender.GLRenderer()
        self.addCleanup(r.close)
        want = self.frames(r)
        self.no_room()
        self.patch(glrender, "TEX_MOST_BYTES", 4 * self.ONE, create=True)         # (a texture is 4/3 of its picture: three of them)
        self.patch(glrender, "FINISH_BYTES", self.ONE, create=True)
        r = glrender.GLRenderer()
        self.addCleanup(r.close)
        self.decoded.clear()
        got = self.frames(r)
        self.assertLessEqual(r.gl.tex_bytes, 4 * self.ONE)
        self.assertEqual(r.gl.tex_bytes, sum(size for _frame, size in r.gl.tex_frame.values()))
        self.assertEqual([self.decoded.count(p) for p in self.pics[:3]], [1] * 3)      # (those kept stay: not each of them every frame)
        for a, b in zip(got, want):
            self.assertTrue((a == b).all())

    def test_what_the_processor_keeps_has_an_end(self):
        r = render.Renderer()
        self.addCleanup(r.close)
        want = self.frames(r)
        self.no_room()
        self.patch(render, "IMAGES_MOST", 4 * self.ONE, create=True)
        r = render.Renderer()
        self.addCleanup(r.close)
        self.decoded.clear()
        got = self.frames(r)
        self.assertLessEqual(r.images_bytes[0], 4 * self.ONE)
        self.assertEqual(r.images_bytes[0], sum(m.bytes for m in r.images.values()))
        for a, b in zip(got, want):
            self.assertTrue((a == b).all())

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_a_file_replaced_while_its_clip_is_away_is_read_again(self):
        """The decoded picture is let go meanwhile, the texture is not."""
        path = os.path.join(self.dir.name, "changing.png")
        shutil.copyfile(self.pics[0], path)
        r, proj = glrender.GLRenderer(), self.project([path])
        self.addCleanup(r.close)
        proj["tracks"][0]["clips"][0]["duration_us"] = S
        proj["tracks"].append({"id": "more", "name": "", "kind": "video", "clips": [clip("end", self.pics[7], 0, 2 * S, scale=0.1)]})
        first = pixels(r.render(proj, 0, W, H))
        r.let_go(path)
        for i in range(31, 36):
            r.render(proj, i, W, H)
        same = pixels(r.render(proj, 0, W, H))
        self.assertTrue((same == first).all())
        self.assertEqual(self.decoded.count(path), 1)                # (the same file: the card has it)
        for i in range(31, 36):
            r.render(proj, i, W, H)
        shutil.copyfile(self.pics[4], path)
        os.utime(path, ns=(1, 1))
        self.assertFalse((pixels(r.render(proj, 0, W, H)) == first).all())
        self.assertEqual(self.decoded.count(path), 2)

    def test_levels_of_the_file_that_was_there_before_go_when_it_is_read_again(self):
        path = os.path.join(self.dir.name, "grown.png")
        shutil.copyfile(self.pics[0], path)
        mips = render.Mips(path)
        small = pixels(mips.at(100, 75))
        mips.drop(0)                                                 # (as of a big picture: only the level drawn is kept)
        shutil.copyfile(self.pics[4], path)
        os.utime(path, ns=(1, 1))
        mips.at(200, 150)                                            # zoomed into: read again
        self.assertEqual(mips.stamp, render.upright.stamp(path))
        self.assertFalse((pixels(mips.at(100, 75)) == small).all())
        self.assertEqual(mips.bytes, sum(x.sizeInBytes() for x in mips.levels.values()))

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_a_level_zoomed_into_for_a_moment_goes(self):
        self.patch(render, "IMAGE_CACHE_BYTES", self.ONE)
        self.patch(render, "WHOLE_KEPT_PX", 100)
        r, proj = glrender.GLRenderer(), self.project(self.pics[:2])
        self.addCleanup(r.close)
        tf = proj["tracks"][0]["clips"][0]["transform"]
        for scale, n in ((0.15, 2), (0.8, 2), (0.15, 6)):
            tf["scale"] = scale
            self.frames(r, n, proj)
        self.assertLessEqual(r.images_bytes[0], self.ONE)

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_a_little_over_the_budget_what_is_drawn_stays_decoded(self):
        """(another size of it, when it is zoomed, is made from it: not read from the file while playing)"""
        self.patch(render, "IMAGE_CACHE_BYTES", round(6.7 * self.ONE))       # eight: 1.2 times over
        self.patch(glrender, "TEX_CACHE_BYTES", 2 * self.ONE)
        r, proj = glrender.GLRenderer(), self.project()
        self.addCleanup(r.close)
        self.frames(r, 5, proj)
        self.assertEqual(sorted(r.images), self.pics)
        for t in proj["tracks"]:
            t["clips"][0]["transform"]["scale"] = 0.15
        reads = []
        real = render.upright.load
        self.patch(render.upright, "load", lambda p: reads.append(p) or real(p))
        self.frames(r, 1, proj)
        self.assertEqual(reads, [])


@unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
class Solids(unittest.TestCase):
    """A 純色 is one colour from edge to edge: drawn from a picture of the smallest size (Renderer.asset, flat) it is the same
    as from one made as large as it shows."""

    def solid(self, cid, colour, w=None, h=None, **kw):
        from kiasecut import assets
        q = assets.make(assets.get("solid.custom"), "#ff8800", "#113355", W, H)
        q["color"] = colour
        if w:
            q.update(w=w, h=h)
        tf = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
        tf.update(kw.pop("tf", {}))
        c = {"id": cid, "type": "image", "name": cid, "start_us": 0, "duration_us": 2 * S, "source_start_us": 0,
             "media": {"path": "", "width": q["w"], "height": q["h"]}, "asset": q, "transform": tf}
        c.update(kw)
        return c

    def test_solids_drawn_from_a_small_picture_are_the_same(self):
        keyed = {"keys": [[0, [0.9, 0.2, 0.1, 0.07], 0, 0, 0, 0], [2 * S, [0.1, 0.5, 1.0, 0.93], 0, 0, 0, 0]]}
        p = project.new(1280, 720, 30.0)
        p["tracks"] = [
            {"id": "t0", "kind": "video", "name": "", "clips": [self.solid("bg", "#203040")]},
            {"id": "t1", "kind": "video", "name": "", "clips": [self.solid("fade", keyed)]},
            {"id": "t2", "kind": "video", "name": "", "clips": [self.solid("turned", "#31c48d", 333, 127, tf={"x": -0.4, "y": 0.3, "rotation": 23.0,
                                                                                                           "opacity": 0.6, "scale": 1.37})]},
            {"id": "t3", "kind": "video", "name": "", "clips": [self.solid("mixed", keyed, 500, 290, blend="overlay", tf={"x": 0.35, "y": -0.2,
                                                                                                                        "scale": 0.83})]},
            {"id": "t4", "kind": "video", "name": "", "clips": [self.solid("cut", "#ffe066", 400, 400, tf={"x": 0.5, "y": 0.5, "rotation": 45.0},
                                                                           mask={"enabled": True, "kind": "circle", "cx": 0.0, "cy": 0.0, "w": 0.8,
                                                                                 "h": 0.6, "rotation": 0.0, "feather": 0.2, "invert": False})]},
        ]
        project.refresh_duration(p)
        project.link(p)
        asked = []

        def draw(flat):
            r = glrender.make(lambda *a: None)
            whole = r.asset
            if not flat:
                r.asset = lambda q, w, h, flat=False: whole(q, w, h)
            else:
                r.asset = lambda q, w, h, flat=False: asked.append(whole(q, w, h, flat).width()) or whole(q, w, h, flat)
            try:
                return [pixels(r.render(p, f, 1280, 720)) for f in (0, 1, 17, 30, 44, 59)], list(r.errors)
            finally:
                r.close()
        a, ea = draw(False)
        b, eb = draw(True)
        self.assertEqual((ea, eb), ([], []))
        self.assertLessEqual(max(asked), 64)                  # (and they were drawn from the small ones)
        for i, (x, y) in enumerate(zip(a, b)):
            self.assertTrue(x[..., :3].any())
            self.assertTrue((x == y).all(), f"frame {i}: {int(abs(x - y).max())}")


class Tints(unittest.TestCase):
    """A shape of which only the colours have keyframes is drawn from one picture of where its fill and outline are, coloured as
    it is drawn (Renderer.tint_of, tint_picture, tint_colour): what the painter makes of its SVG, within a level or two of 255."""

    def shape(self, key, cid="s", **params):
        from kiasecut import assets
        q = assets.make(assets.get(key), "#ff8800", "#113355", 1280, 720)
        if q["family"] == "path":
            q.update(paths=[{"nodes": [[0.1, 0.8, 0, 0, 0.1, -0.3], [0.5, 0.1, -0.2, 0, 0.2, 0], [0.9, 0.8, -0.1, -0.3, 0, 0]], "closed": True}],
                     w=300, h=180)
        q.update(params)
        tf = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
        return {"id": cid, "type": "image", "name": cid, "start_us": 0, "duration_us": 2 * S, "source_start_us": 0,
                "media": {"path": "", "width": q["w"], "height": q["h"]}, "asset": q, "transform": tf}

    KEYED = {"keys": [[0, [0.9, 0.2, 0.1, 0.07], 0, 0, 0, 0], [2 * S, [0.1, 0.5, 1.0, 0.93], 0, 0, 0, 0]]}
    KEYED2 = {"keys": [[0, [0.0, 0.9, 0.4, 1.0], 0, 0, 0, 0], [S, [1.0, 1.0, 0.0, 0.3], 0, 0, 0, 0], [2 * S, [0.2, 0.1, 0.6, 1.0], 0, 0, 0, 0]]}

    def test_which_shapes(self):
        r = render.Renderer()
        on = dict(stroke_on=True, stroke=9)
        yes = self.shape("shape.star", color=self.KEYED, stroke_color=self.KEYED2, **on)
        got = r.tint_of(yes, S // 2)
        self.assertIsNotNone(got)
        from kiasecut import assets
        at = assets.at(yes["asset"], S // 2)
        self.assertEqual(got[1:], (at["color"], at["stroke_color"]))
        self.assertEqual({k: v for k, v in got[0].items() if "color" not in k}, {k: v for k, v in at.items() if "color" not in k})
        self.assertIsNone(r.tint_of(self.shape("shape.star", **on), 0))                                      # (nothing moves: drawn as ever)
        self.assertIsNone(r.tint_of(self.shape("shape.star", color=self.KEYED, w={"keys": [[0, 100, 0, 0, 0, 0], [S, 300, 0, 0, 0, 0]]}), 0))
        self.assertIsNone(r.tint_of(self.shape("shape.star", color=self.KEYED, fill_type="gradient"), 0))
        self.assertIsNone(r.tint_of(self.shape("shape.star", color=self.KEYED, fade=40), 0))
        marked = self.shape("path.pen", color=self.KEYED, stroke_end="arrow", **on)
        marked["asset"]["paths"] = [dict(marked["asset"]["paths"][0], closed=False)]
        self.assertTrue(assets.has_marks(assets.at(marked["asset"], 0)))
        self.assertIsNone(r.tint_of(marked, 0))
        pathfx = self.shape("shape.star", color=self.KEYED)
        pathfx["effects"] = [{"id": "e", "filter": project.PATH_FILTER, "graph": {"nodes": {}, "links": []}, "params": {}}]
        self.assertIsNone(r.tint_of(pathfx, 0))
        self.assertIsNone(r.tint_of(self.shape("shape.star", color=self.KEYED, stroke_dash="dash", **on), 0))
        self.assertIsNone(r.tint_of(self.shape("solid.custom", color=self.KEYED), 0))

    def test_the_coverage_coloured_is_what_the_painter_draws(self):
        from kiasecut import assets, svgimage
        rnd = random.Random(11)
        r = render.Renderer()
        worst = 0
        for key, params in (("shape.star", dict(stroke_on=True, stroke=9, stroke_align="inside")),
                            ("shape.star", dict(stroke_on=True, stroke=9, stroke_align="outside", join="round")),
                            ("shape.rect", dict(stroke_on=True, stroke=14, stroke_align="center", radius=30)),
                            ("shape.circle", dict(stroke_on=False)),
                            ("shape.heart", dict(fill=False, stroke_on=True, stroke=6)),
                            ("path.pen", dict(stroke_on=True, stroke=12, stroke_align="inside"))):
            c = self.shape(key, color=self.KEYED, stroke_color=self.KEYED2, **params)
            got = r.tint_of(c, 0)
            self.assertIsNotNone(got, key)
            seen = False
            for trial in range(40):
                fill = assets.hex_of([rnd.random(), rnd.random(), rnd.random(), rnd.choice((1.0, rnd.random(), trial / 39))])
                line = assets.hex_of([rnd.random(), rnd.random(), rnd.random(), rnd.choice((1.0, rnd.random(), 1 - trial / 39))])
                q = dict(got[0], color=fill, stroke_color=line)
                for w in (97.0, 260.0):
                    drawn = r.asset(q, w, w)                                             # (ARGB32 premultiplied: b, g, r, a in memory)
                    whole = np.frombuffer(bytes(drawn.constBits()), np.uint8).reshape(drawn.height(), drawn.width(), 4)[..., [2, 1, 0, 3]].astype(float)
                    cover = pixels(r.tint_picture(got[0], w, w)).astype(float) / 255
                    self.assertEqual(whole.shape, cover.shape)
                    seen = seen or bool(whole.any())
                    f, s = np.array(r.tint_colour(fill)) * 255, np.array(r.tint_colour(line, True)) * 255
                    made = s * cover[..., 1:2] + f * (cover[..., 0:1] - s[3] / 255 * cover[..., 2:3])
                    worst = max(worst, float(abs(np.round(made) - whole).max()))
            self.assertTrue(seen, key)
        self.assertLessEqual(worst, 2.0)                      # (the SVG reader rounds a see-through outline cut by its mask more than once)

    def test_a_shape_squeezed_one_way_is_drawn_that_way(self):
        """A line stretched far wider than it is high is not a square picture of which a few rows show: the squeezed side
        is drawn at what shows of it (8192 x 8192, 268 MB each, were more than the pictures kept: drawn again every frame)."""
        from PIL import Image
        r = render.Renderer()
        q = r.tint_of(self.shape("path.pen", color=self.KEYED), 0)[0]              # (300 x 180)
        square = r.tint_picture(q, 4000.0, 2400.0)                                 # (as it is: its own proportions)
        self.assertEqual((square.width(), square.height()), (4096, 2458))
        wide = r.tint_picture(q, 4000.0, 20.0)
        self.assertEqual((wide.width(), wide.height()), (4096, 128))               # (twice the step 20 px are drawn at)
        self.assertEqual(r.tint_picture(q, 4000.0, 24.0).cacheKey(), wide.cacheKey())
        self.assertEqual(r.tint_picture(q, 4000.0, 400.0).cacheKey(), square.cacheKey())    # (not four times too big: as it was)
        a = np.asarray(Image.fromarray(pixels(square)[..., 0].astype(np.uint8)).resize((4096, 128), Image.BOX), float)
        b = pixels(wide)[..., 0].astype(float)
        self.assertLess(float(abs(a - b).mean()), 1.0)                             # (the square, squeezed: the same coverage)
        tall = r.tint_picture(q, 20.0, 4000.0)
        self.assertEqual((tall.width(), tall.height()), (128, 2458))          # (the long side as it was: by the longer side shown, in the shape's proportions)

    def test_every_size_past_the_most_is_one_picture(self):
        """Pictures of a shape are never longer than svgimage.MAX_PX: every size asked for past that is the same picture, kept once."""
        from kiasecut import svgimage
        self.assertEqual(render.kept_side(4096, 300), 4096)
        self.assertEqual(render.kept_side(8192, 300), "most")
        self.assertEqual(render.kept_side(5793, 300, 200), "most")                  # (with what the outline adds it is past it)
        self.assertEqual(render.kept_side(131072, 130), render.kept_side(262144, 130))
        r = render.Renderer()
        q = dict(r.tint_of(self.shape("shape.star", color=self.KEYED), 0)[0], w=64, h=64)
        a, b = r.asset(q, 20000.0, 20000.0), r.asset(q, 90000.0, 90000.0)
        self.assertEqual(max(a.width(), a.height()), svgimage.MAX_PX)
        self.assertEqual(a.cacheKey(), b.cacheKey())
        self.assertNotEqual(r.asset(q, 3000.0, 3000.0).cacheKey(), a.cacheKey())
        t = r.tint_picture(q, 20000.0, 20000.0)
        self.assertEqual(t.cacheKey(), r.tint_picture(q, 90000.0, 90000.0).cacheKey())

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_shapes_coloured_as_they_are_drawn_are_the_same_picture(self):
        p = project.new(1280, 720, 30.0)
        a = self.shape("shape.star", "a", color=self.KEYED, stroke_color=self.KEYED2, stroke_on=True, stroke=9)
        a["transform"].update(x=-0.5, y=0.3, rotation=17.0, scale=1.3)
        b = self.shape("path.pen", "b", color=self.KEYED2, stroke_color=self.KEYED, stroke_on=True, stroke=12, stroke_align="outside")
        b["transform"].update(x=0.4, y=0.2, scale=0.71, opacity=0.8)
        c = self.shape("shape.rect", "c", color=self.KEYED, stroke_on=True, stroke=20, stroke_align="center", radius=24)
        c.update(blend="screen")
        c["transform"].update(x=0.1, y=-0.4, rotation=-33.0)
        d = self.shape("shape.heart", "d", stroke_on=True, stroke=5)          # (nothing of it moves: drawn as ever)
        d["transform"].update(x=-0.4, y=-0.4)
        e = self.shape("shape.circle", "e", color=self.KEYED2)
        e["transform"].update(x=0.6, y=-0.5, scale=0.5)
        e["mask"] = {"enabled": True, "kind": "rectangle", "cx": 0.0, "cy": 0.0, "w": 0.7, "h": 0.5, "rotation": 20.0, "feather": 0.3, "invert": False}
        bg = self.shape("solid.custom", "bg", color="#2a3140")
        p["tracks"] = [{"id": f"t{i}", "kind": "video", "name": "", "clips": [k]} for i, k in enumerate((bg, a, b, c, d, e))]
        project.refresh_duration(p)
        project.link(p)
        frames = (0, 1, 13, 30, 31, 47, 59)

        def draw(view, tint):
            was, glrender.TINT = glrender.TINT, tint
            r = glrender.make(lambda *a: None)
            try:
                return [pixels(r.render(view, f, 1280, 720)) for f in frames], list(r.errors), [k for k in r.images if k[0] == "tint"]
            finally:
                glrender.TINT = was
                r.close()
        plain, e0, t0 = draw(dict(p, shared_copy=True), False)
        tinted, e1, t1 = draw(dict(p, shared_copy=True), True)
        other, e2, t2 = draw(p, True)                         # (not the preview's copy: drawn as ever)
        self.assertEqual((e0, e1, e2), ([], [], []))
        self.assertEqual((len(t0), len(t2)), (0, 0))
        self.assertEqual(len(t1), 4)                          # (a, b, c, e: one picture each for all the frames)
        for i, (x, y, z) in enumerate(zip(plain, tinted, other)):
            self.assertTrue((x == z).all())
            # (2 levels on a card; 3 where OpenGL is drawn by the processor - Mesa's llvmpipe, the test machines - which rounds the
            #  blend between two px of the coverage its own way)
            self.assertLessEqual(int(abs(x - y).max()), 3, f"frame {frames[i]}")
            # (where a see-through outline lies over the fill the painter rounded twice, the card once: a level off there)
            self.assertLess(float((abs(x - y).max(axis=2) > 0).mean()), 0.1, f"frame {frames[i]}")


@unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
class Uniforms(unittest.TestCase):
    def test_a_uniform_is_sent_when_it_changes_and_only_then(self):
        gl = glrender.GL()
        try:
            prog = gl.composite
            gl.put(prog, "opacity", 0.25)
            self.assertAlmostEqual(prog["opacity"].value, 0.25)
            prog["opacity"].value = 0.5                       # (behind its back: put keeps what it sent)
            gl.put(prog, "opacity", 0.25)
            self.assertAlmostEqual(prog["opacity"].value, 0.5)
            gl.put(prog, "opacity", 0.75)
            self.assertAlmostEqual(prog["opacity"].value, 0.75)
        finally:
            gl.ctx.release()


if __name__ == "__main__":
    unittest.main()
