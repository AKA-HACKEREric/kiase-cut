"""The live renderer's work ahead of and around the drawing (a view that is never written into, view["shared_copy"]): pictures
decoded before their frame on other threads (render.Ahead, Renderer.look_ahead), the clips of a track found by frame number
(Renderer.frame_clips), uniforms sent only when they change (glrender.GL.put) - the picture is the same, pixel for pixel."""
import os
import random
import sys
import tempfile
import time
import unittest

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
