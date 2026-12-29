"""An effect that shows parts of a clip in another place than they are (a flip, a turn, a shake) is given what of the clip lies off
the picture too (render.room_round): a ring turned and flipped came out with bars drawn from the picture's edge. Both renderers."""
import copy
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTransform  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, glrender, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 320, 180
FLIP = {"id": "e", "filter": "builtin:mirror", "params": {"flip_x": True}}


def flip(**more):
    return dict(copy.deepcopy(FLIP), **more)


def pixels(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4)[..., :3].astype(np.float64)


class OffPictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "arcs.png")
        im = QImage(W, W, QImage.Format_ARGB32_Premultiplied)      # two arcs, unlike each other when flipped
        im.fill(0)
        p = QPainter(im)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#ffffff"), 16))
        p.drawArc(QRectF(20, 20, W - 40, W - 40), 16 * 10, 16 * 80)
        p.setPen(QPen(QColor("#ff8000"), 16))
        p.drawArc(QRectF(20, 20, W - 40, W - 40), 16 * 200, 16 * 60)
        p.end()
        im.save(cls.path)
        try:
            fx.Engine()
            cls.fx = True
        except Exception:
            cls.fx = False

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        if not self.fx:
            self.skipTest("no OpenGL for filters")

    def arcs(self, **tf):
        c = clip("c", 0, 2 * S)
        c["media"] = {"path": self.path, "width": W, "height": W}
        c["transform"].update(tf)
        return c

    def group(self, inside, **tf):
        g = clip("g", 0, 2 * S, type="group", tracks=[{"id": "gt", "kind": "video", "name": "v", "clips": [inside]}])
        del g["media"]
        g["transform"].update(tf)
        return g

    def view(self, c):
        return {"width": W, "height": H, "fps": 30, "duration_us": 2 * S, "compounds": {},
                "tracks": [{"id": "t0", "kind": "video", "name": "v", "clips": [c]}]}

    def same_as_flipped(self, make, margin=0.0, tol=1.5):
        """The clip make(...) with 鏡像 on it looks as it does with 翻轉 in its transform."""
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            with self.subTest(renderer=type(r).__name__):
                one, other = make(), make()
                one["effects"] = [flip()]
                other["transform"]["flip_h"] = True
                a, b = (pixels(r.render(self.view(c), 0, W, H, margin=margin)) for c in (one, other))
                self.assertFalse(r.errors)
                self.assertGreater(b.max(), 100)
                self.assertLess(np.abs(a - b).mean(), tol)
                self.assertLess((np.abs(a - b).max(axis=2) > 90).mean(), 0.004)

    def test_a_group_turned_and_bigger_than_the_canvas(self):
        for turn in (0.0, 30.0, 60.0):
            with self.subTest(turn=turn):
                self.same_as_flipped(lambda: self.group(self.arcs(scale=2.0), rotation=turn))

    def test_a_group_put_to_one_side(self):
        self.same_as_flipped(lambda: self.group(self.arcs(scale=1.8), x=0.7, y=-0.4, rotation=20.0))

    def test_a_clip_put_to_one_side(self):
        self.same_as_flipped(lambda: self.arcs(scale=1.9, x=0.8, y=0.3))

    def test_the_canvas_drawn_with_a_margin(self):
        self.same_as_flipped(lambda: self.group(self.arcs(scale=2.0), rotation=30.0), margin=0.2)

    def test_an_effect_inside_keeps_its_frame(self):
        """What a clip in the group is drawn with does not change with the room its group is given."""
        def make():
            inside = self.arcs(scale=2.0)
            inside["effects"] = [{"id": "v", "filter": "builtin:vignette", "params": {}}]
            return self.group(inside, rotation=30.0)
        self.same_as_flipped(make)

    def test_after_a_node_graph(self):
        """A node graph before the flip works on the bigger picture the same."""
        graph = {"nodes": {"input": {"type": "input", "x": 0, "y": 0}, "output": {"type": "output", "x": 9, "y": 0},
                           "n": {"type": "filter", "ref": "builtin:mirror", "x": 5, "y": 0}},
                 "links": [{"from": "input", "to": "n", "socket": "src"}, {"from": "n", "to": "output", "socket": "src"}]}
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            with self.subTest(renderer=type(r).__name__):
                one, other = (self.group(self.arcs(scale=2.0), rotation=30.0) for _ in range(2))
                one["effects"] = [{"id": "g", "filter": fx.GRAPH, "graph": copy.deepcopy(graph), "params": {"n.flip_x": True}}]
                other["effects"] = [flip()]
                a, b = (pixels(r.render(self.view(c), 0, W, H)) for c in (one, other))
                self.assertFalse(r.errors)
                self.assertLess(np.abs(a - b).mean(), 0.5)


class RoomTests(unittest.TestCase):
    def middle(self, turn=0.0, scale=1.0, w=W, h=H):
        return QTransform().translate(w / 2, h / 2).rotate(turn).scale(scale, scale)

    def test_none_when_there_is_nothing_to_bring_in(self):
        blur = {"id": "b", "filter": "builtin:blur", "params": {}}
        whole = (W, H)
        for name, effects, wt, group in (("as big as the picture", [flip()], self.middle(), True),
                                         ("smaller than it", [flip()], self.middle(30, 0.4), False),
                                         ("switched off", [flip(disabled=True)], self.middle(30), True),
                                         ("an effect that stays in place", [blur], self.middle(30), True)):
            with self.subTest(name):
                self.assertIsNone(render.room_round(effects, 0, wt, whole, W, H, group))

    def test_the_picture_has_a_limit(self):
        for turn, scale in ((30, 1), (45, 1), (10, 12)):
            for w, h in ((3840, 2160), (7680, 4320)):
                with self.subTest(turn=turn, scale=scale, w=w):
                    room = render.room_round([flip()], 0, self.middle(turn, scale, w, h), (w, h), w, h, True) or (0, 0, 0, 0)
                    self.assertLessEqual((w + room[0] + room[2]) * (h + room[1] + room[3]), max(render.LIVE_LAYER_PX, w * h))


if __name__ == "__main__":
    unittest.main()
