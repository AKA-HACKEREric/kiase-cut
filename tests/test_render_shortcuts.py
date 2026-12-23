"""The live renderer's shortcuts for a view that is never written into (view["shared_copy"]) and for plain compounds and
groups (glrender.FLAT): the picture is the same as without them - pixel for pixel for the first; within one level of 255
for the second, within a few levels of 255 where see-through clips overlap (each layer in between rounded the colours once more)."""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QRadialGradient  # noqa: E402

from kiasecut import curves, edit, glrender, project, render  # noqa: E402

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
            "media": {"path": path, "width": 200, "height": 200}, "transform": t}


@unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
class Shortcuts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.pics = []
        for i, colour in enumerate(("#e8590c", "#1d4fd8", "#2b8a3e", "#f5f5f5")):
            im = QImage(200, 200, QImage.Format_ARGB32_Premultiplied)
            im.fill(Qt.transparent)
            p = QPainter(im)
            g = QRadialGradient(QPointF(100, 100), 100) if i % 2 else QLinearGradient(0, 0, 200, 200)
            c = QColor(colour)
            g.setColorAt(0, c)
            c.setAlpha(60)                                   # (see-through: where clips overlap the order of laying shows)
            g.setColorAt(1, c)
            p.fillRect(im.rect(), g)
            p.end()
            path = os.path.join(cls.dir, f"p{i}.png")
            im.save(path)
            cls.pics.append(path)

    def project(self):
        p = project.new(W, H, 30.0)
        a, b, c, d = self.pics
        many = [{"id": f"m{i}", "kind": "video", "name": "", "clips": [clip(f"k{i}", self.pics[i % 4], (i % 5) * S, S + i * 20000,
                                                                              x=-0.8 + 0.05 * i, y=0.3, scale=0.25)]}
                for i in range(30)]                          # (a level of many tracks, each with a clip now and then)
        p["tracks"] = [
            {"id": "t0", "kind": "video", "name": "", "clips": [clip("bg", a, 0, 6 * S, scale=1.2)]},
            {"id": "t1", "kind": "video", "name": "", "clips": [clip("g1", b, 0, 3 * S, x=-0.3, opacity=0.7), clip("late", d, 3 * S + 33333, 2 * S)]},
            {"id": "t2", "kind": "video", "name": "", "clips": [clip("g2", c, S // 2, 3 * S, x=0.2, y=0.2, rotation=20.0)]},
            {"id": "t3", "kind": "video", "name": "", "clips": [clip("c1", d, 0, 4 * S, x=0.5, scale=0.6), clip("c1b", a, 4 * S, S)]},
            {"id": "t4", "kind": "video", "name": "", "clips": [clip("c2", b, S, 4 * S, x=0.4, y=-0.3, scale=0.5, opacity=0.5)]},
            {"id": "t5", "kind": "video", "name": "", "clips": [clip("mul", c, 0, 5 * S, x=-0.6, y=-0.4, scale=0.5, blend="multiply")]},
            *many,
        ]
        g1 = edit.find(p, "g1")[1]
        g1["transform"]["x"] = {"keys": [[0, -0.5, 0, 0, 300000, 0.2], [S, 0.0, -300000, 0, 300000, 0], [2 * S, 0.4, -300000, 0, 0, 0],
                                         [3 * S, -0.2, 0, 0, 0, 0]]}
        project.refresh_duration(p)
        project.link(p)
        edit.make_group(p, p, ["g1", "g2"])                 # a plain group: nothing in it but clips lying over each other
        edit.make_compound(p, p, ["c1", "c2"])              # a plain compound the size of the canvas
        edit.make_group(p, p, ["mul", "k0", "k1"])          # a group with a blend mode inside: keeps its own layer
        project.link(p)
        return p

    def frames(self, view, flat):
        was, glrender.FLAT = glrender.FLAT, flat
        r = glrender.make(lambda *a: None)
        try:
            return [pixels(r.render(view, f, W, H)) for f in (0, 7, 20, 31, 45, 59, 60, 61, 75, 95, 100, 121, 140, 150)], list(r.errors)
        finally:
            glrender.FLAT = was
            r.gl.ctx.release()

    def test_plain_compounds_and_groups_drawn_straight_are_the_same_picture(self):
        p = self.project()
        a, ea = self.frames(p, False)
        b, eb = self.frames(p, True)                         # (not the preview's view - an export: never drawn straight)
        c, ec = self.frames(dict(p, shared_copy=True), True)
        self.assertEqual((ea, eb, ec), ([], [], []))
        self.assertTrue(any(x.any() for x in a))
        differ = 0
        for i, (x, y, z) in enumerate(zip(a, b, c)):
            self.assertEqual(int(abs(x - y).max()), 0, f"frame {i}")
            differ += int((x != z).any())                    # (a level or two of 255 at most: each layer in between rounded once more)
            self.assertLessEqual(int(abs(x - z).max()), 3, f"frame {i}")
        self.assertGreater(differ, 0)                        # (the preview did draw them straight)

    def test_a_group_with_an_effect_inside_keeps_its_layer(self):
        """An effect works on a layer the size of what its clip is drawn on: a group's own layer is 2 px more round the
        target, so a group with an effect anywhere inside it - or cut by a compound - is not drawn straight."""
        a_, b_, c_, d_ = self.pics
        for where in ("child", "deep", "mask"):
            p = project.new(W, H, 30.0)
            p["tracks"] = [
                {"id": "t0", "kind": "video", "name": "", "clips": [clip("bg", a_, 0, 2 * S, scale=1.2)]},
                {"id": "t1", "kind": "video", "name": "", "clips": [clip("e1", b_, 0, 2 * S, x=-0.3, scale=0.9)]},
                {"id": "t2", "kind": "video", "name": "", "clips": [clip("e2", c_, 0, 2 * S, x=0.3, y=0.1, scale=0.7)]},
                {"id": "t3", "kind": "video", "name": "", "clips": [clip("m1", d_, 0, 2 * S, scale=0.8)]},
            ]
            project.refresh_duration(p)
            if where != "mask":
                edit.add_effect(p, "e1", "builtin:blender_lens_distortion")
                edit.add_effect(p, "e1", "builtin:mirror")
                edit.add_effect(p, "e2", "builtin:blur")
            else:
                edit.add_effect(p, "m1", "builtin:blur")
                edit.make_compound(p, p, ["m1"])
                comp = next(k for t in p["tracks"] for k in t["clips"] if k.get("compound_id"))
                comp["transform"]["opacity"] = 0.0
                edit.find(p, "e1")[1]["mask"] = {"kind": "compound", "compound_id": comp["compound_id"], "matte": "alpha", "enabled": True,
                                                 "invert": False, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0, "feather": 0.0, "t_off": 0}
            g = edit.make_group(p, p, ["e1", "e2"])
            if where == "deep":
                edit.make_group(p, p, [g["id"]])             # (the effect is in a group in the group)
            project.link(p)
            view = dict(p, shared_copy=True)
            a, ea = self.frames(view, False)
            b, eb = self.frames(view, True)
            self.assertEqual((ea, eb), ([], []), where)
            for i, (x, y) in enumerate(zip(a, b)):
                self.assertTrue(x.any())
                self.assertEqual(int(abs(x - y).max()), 0, f"{where}, frame {i}")

    def test_a_view_never_written_into_is_drawn_the_same(self):
        p = self.project()
        a, ea = self.frames(p, False)
        b, eb = self.frames(dict(p, shared_copy=True), False)
        c, ec = self.frames(dict(p, shared_copy=True), True)
        self.assertEqual((ea, eb, ec), ([], [], []))
        for i, (x, y, z) in enumerate(zip(a, b, c)):
            self.assertEqual(int(abs(x - y).max()), 0, f"frame {i}")
            self.assertLessEqual(int(abs(x - z).max()), 3, f"frame {i} (drawn straight)")

    def test_only_the_tracks_with_a_clip_near_the_time_are_gone_through(self):
        p = dict(self.project(), shared_copy=True)
        r = render.Renderer(lambda *a: None)
        r.begin(p)
        tracks = p["tracks"]
        for t in (0, S // 2, S, 2 * S + 500000, 3 * S, 5 * S, 6 * S - 1):
            near = list(r.tracks_near(tracks, t))
            self.assertEqual([i for i, _t in near], sorted(i for i, _t in near))
            shown = [i for i, tr in enumerate(tracks) if any(render.on_frame(c, t, 30.0) for c in tr["clips"])]
            self.assertTrue(set(shown) <= {i for i, _t in near}, t)
        self.assertLess(len(list(r.tracks_near(tracks, 5 * S + 500000))), len(tracks))
        self.assertIs(r.tracks_near(tracks, S), r.tracks_near(tracks, S + 1000))       # (kept by second)

    def test_clips_of_a_month_are_not_entered_second_by_second(self):
        month = 30 * 86400 * S                           # (KiaseLive's scenes: a layer never ends)
        clip = lambda i, start, length: {"id": f"c{i}", "type": "image", "start_us": start, "duration_us": length}
        tracks = [{"id": f"t{i}", "kind": "video", "clips": [clip(i, 0, month)]} for i in range(30)]
        tracks.append({"id": "short", "kind": "video", "clips": [clip(30, 5 * S, S)]})
        r = render.Renderer(lambda *a: None)
        r.begin({"tracks": tracks, "compounds": {}, "shared_copy": True, "width": 64, "height": 36, "fps": 30.0})
        self.assertTrue(r.trust)
        for t in (0, 5 * S, month // 2, month - 1):
            self.assertEqual([i for i, _t in r.tracks_near(tracks, t)], list(range(31 if t == 5 * S else 30)), t)
        _tracks, by_s, _always, kept = r._facts[("near", id(tracks))]
        self.assertLess(len(by_s), 10)
        for h in range(500):
            r.tracks_near(tracks, h * 3600 * S)
        self.assertLess(len(kept), 10)                   # (nor is one more list kept for every second it runs)


class Keys(unittest.TestCase):
    def test_a_key_is_found_the_same_among_many(self):
        keys = [[i * 1000, float(i % 7), -200, 0.1, 200, -0.1] for i in range(500)]
        p = {"keys": keys}

        def slow(t):                                         # (as value() looked for the pair of keys before)
            for a, b in zip(keys, keys[1:]):
                if a[0] <= t <= b[0]:
                    return a, b
        for t in (0, 1, 999, 1000, 1001, 250500, 498999, 499000):
            a, b = slow(t) or (keys[-2], keys[-1])
            want = curves.value({"keys": [a, b]}, t)
            self.assertAlmostEqual(curves.value(p, t), want, places=9, msg=str(t))

    def test_keys_out_of_order_are_still_read(self):
        p = {"keys": [[0, 0.0, 0, 0, 0, 0], [2000, 2.0, 0, 0, 0, 0], [1000, 1.0, 0, 0, 0, 0], [3000, 3.0, 0, 0, 0, 0]]}
        self.assertIsInstance(curves.value(p, 1500), float)


if __name__ == "__main__":
    unittest.main()
